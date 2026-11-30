"""Recorrência: decide se há dado novo, registra o histórico de efeitos e a carta de controle.

Contrato (não mudar nomes sem registrar em docs/decisoes.md):
- runs/estado.json: último mês usado, hash dos dados, metadados dos arquivos usados.
- runs/historico_efeitos.csv: só acrescenta linhas (CAMPOS_HISTORICO).

A execução recorrente nunca muda a especificação: usa sempre a mesma ficha congelada.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

ESTADO = Path("runs/estado.json")
HISTORICO = Path("runs/historico_efeitos.csv")

CAMPOS_HISTORICO = [
    "run_id", "executado_em", "ultimo_mes_dados", "hash_dados", "ficha_versao", "pipeline_versao",
    "contract_version", "git_commit", "efeito", "ic_inf", "ic_sup", "nivel", "n_tratados",
    "n_coortes", "status_carta", "motivo",
]
STATUS_CARTA = {"ok", "atencao", "alerta", "dado"}


# ---------------------------------------------------------------------------
# Estado e decisão
# ---------------------------------------------------------------------------

def carregar_estado(caminho: Path = ESTADO) -> dict | None:
    """Lê runs/estado.json (None se ainda não existe)."""
    caminho = Path(caminho)
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else None


def salvar_estado(estado: dict, caminho: Path = ESTADO) -> None:
    """Grava runs/estado.json."""
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    Path(caminho).write_text(json.dumps(estado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def metadados_arquivos(lista: pd.DataFrame, inicio: str, ultimo_ref: str) -> dict:
    """{ref: {tamanho, data_publicacao}} dos arquivos do intervalo, como a API do BCB lista."""
    ini = inicio.replace("-", "")
    sel = lista[(lista["ref"] >= ini) & (lista["ref"] <= ultimo_ref)]
    return {str(r.ref): {"tamanho": int(r.Tamanho), "data_publicacao": str(r.DataPublicacao)}
            for r in sel.itertuples()}


def decidir(lista: pd.DataFrame, estado: dict | None, inicio: str) -> dict:
    """Compara a listagem do BCB com o estado.

    Devolve {"acao": "rodar" | "sem_dado_novo", "motivo", "ultimo_publicado", "refs_alterados"}.
    - sem estado → rodar (primeira_execucao)
    - último mês publicado > último usado → rodar (novo_dado)
    - mesmo último mês e metadados iguais → sem_dado_novo
    - mesmo último mês e metadados diferentes → rodar (verificar_revisao): arquivos já usados
      foram republicados; o hash dos dados decide depois se houve revisão de conteúdo.
    """
    ultimo_ref = str(lista["ref"].max())
    ultimo = f"{ultimo_ref[:4]}-{ultimo_ref[4:]}"
    base = {"ultimo_publicado": ultimo, "refs_alterados": []}
    if not estado:
        return base | {"acao": "rodar", "motivo": "primeira_execucao"}
    if ultimo > estado["ultimo_mes_dados"]:
        return base | {"acao": "rodar", "motivo": "novo_dado"}
    atuais = metadados_arquivos(lista, inicio, estado["ultimo_mes_dados"].replace("-", ""))
    antigos = estado.get("arquivos", {})
    alterados = sorted(r for r in set(atuais) | set(antigos) if atuais.get(r) != antigos.get(r))
    if not alterados:
        return base | {"acao": "sem_dado_novo", "motivo": "sem_dado_novo"}
    return base | {"acao": "rodar", "motivo": "verificar_revisao", "refs_alterados": alterados}


def motivo_final(decisao: dict, estado: dict | None, hash_dados: str) -> str:
    """Motivo gravado no histórico depois da execução."""
    if decisao["motivo"] == "verificar_revisao":
        return "dado_revisado" if estado and hash_dados != estado.get("hash_dados") else "republicado_sem_mudanca"
    return decisao["motivo"]


def invalidar_cache(refs: list[str], lista: pd.DataFrame, raw_dir: Path) -> list[Path]:
    """Apaga do cache os arquivos republicados, para que sejam baixados de novo."""
    apagados = []
    for ref in refs:
        linha = lista[lista["ref"] == ref.replace("-", "")]
        if linha.empty:
            continue
        caminho = Path(raw_dir) / "agencia" / Path(linha["url"].iloc[0]).name
        if caminho.exists():
            caminho.unlink()
            apagados.append(caminho)
    return apagados


# ---------------------------------------------------------------------------
# Histórico e carta de controle
# ---------------------------------------------------------------------------

def ler_historico(caminho: Path = HISTORICO) -> list[dict]:
    """Linhas do histórico (lista vazia se não existe)."""
    caminho = Path(caminho)
    if not caminho.exists():
        return []
    with caminho.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def acrescentar_historico(linha: dict, caminho: Path = HISTORICO) -> None:
    """Acrescenta uma linha (nunca reescreve as anteriores)."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    novo = not caminho.exists()
    with caminho.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_HISTORICO, extrasaction="raise")
        if novo:
            w.writeheader()
        w.writerow({c: ("" if linha.get(c) is None else linha.get(c)) for c in CAMPOS_HISTORICO})


def _float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def status_carta(historico: list[dict], nova: dict, gate_dados_ok: bool) -> tuple[str, str]:
    """Status da nova execução na carta de controle. Devolve (status, explicação).

    - gate de dados reprovado ou dado revisado → `dado` (não conta como mudança de efeito)
    - baseline = primeira execução `causal_candidata` da mesma ficha; sem baseline → `atencao`
      (a própria execução vira baseline se for `causal_candidata` → `ok`)
    - nível cai de `causal_candidata` (execução contada anterior) para outro → `alerta`
    - efeito fora do IC da baseline em duas execuções contadas seguidas → `alerta`; em uma → `atencao`
    """
    if not gate_dados_ok:
        return "dado", "gate de dados reprovado: não conta como mudança de efeito"
    if nova.get("motivo") == "dado_revisado":
        return "dado", "BCB revisou arquivos já publicados: não conta como mudança de efeito"
    mesma = [h for h in historico if h.get("ficha_versao") == nova.get("ficha_versao")]
    base = next((h for h in mesma if h.get("nivel") == "causal_candidata"
                 and _float(h.get("efeito")) is not None), None)
    contadas = [h for h in mesma if h.get("status_carta") != "dado"]
    anterior = contadas[-1] if contadas else None
    if base is None:
        if nova.get("nivel") == "causal_candidata":
            return "ok", "primeira execução causal_candidata desta ficha: define a baseline"
        return "atencao", "sem baseline: nenhuma execução causal_candidata desta ficha ainda"
    if anterior is not None and anterior.get("nivel") == "causal_candidata" \
            and nova.get("nivel") != "causal_candidata":
        return "alerta", f"nível caiu de causal_candidata para {nova.get('nivel')}"
    lo, hi = _float(base["ic_inf"]), _float(base["ic_sup"])

    def fora(h: dict) -> bool:
        e = _float(h.get("efeito"))
        return e is None or not (lo <= e <= hi)

    if fora(nova):
        apos_base = contadas[contadas.index(base) + 1:] if base in contadas else []
        if apos_base and fora(apos_base[-1]):
            return "alerta", "efeito fora do IC da baseline em duas execuções seguidas"
        return "atencao", "efeito fora do IC da baseline"
    return "ok", "efeito dentro do IC da baseline"


def linha_historico(ctx: dict, git_commit: str | None, motivo: str) -> dict:
    """Monta a linha do histórico a partir do ctx de uma execução real."""
    r = ctx.get("resultado") or {}
    v = ctx.get("versoes", {})
    return {
        "run_id": ctx["run_id"], "executado_em": datetime.now().isoformat(timespec="seconds"),
        "ultimo_mes_dados": ctx.get("ultimo_mes_dados"), "hash_dados": ctx.get("hash_dados"),
        "ficha_versao": v.get("ficha_versao"), "pipeline_versao": v.get("pipeline_versao"),
        "contract_version": v.get("contract_version"), "git_commit": git_commit,
        "efeito": None if r.get("efeito") is None else round(r["efeito"], 6),
        "ic_inf": None if r.get("ic_inf") is None else round(r["ic_inf"], 6),
        "ic_sup": None if r.get("ic_sup") is None else round(r["ic_sup"], 6),
        "nivel": r.get("nivel", "inconclusivo"), "n_tratados": r.get("n_tratados"),
        "n_coortes": r.get("n_coortes"), "motivo": motivo,
    }


def registrar_execucao(ctx: dict, git_commit: str | None, motivo: str,
                       historico: Path = HISTORICO, estado_path: Path = ESTADO) -> dict:
    """Acrescenta a linha no histórico (com status da carta) e atualiza o estado."""
    linha = linha_historico(ctx, git_commit, motivo)
    status, explicacao = status_carta(ler_historico(historico), linha,
                                      bool(ctx.get("gate", {}).get("ok", False)))
    linha["status_carta"] = status
    acrescentar_historico(linha, historico)
    lista = ctx.get("lista")
    p = ctx.get("params", {})
    estado = {
        "run_id": ctx["run_id"], "ultimo_mes_dados": ctx.get("ultimo_mes_dados"),
        "hash_dados": ctx.get("hash_dados"), "nivel": linha["nivel"], "status_carta": status,
        "ficha_versao": linha["ficha_versao"], "uf": p.get("uf"), "inicio": p.get("inicio"),
        "atualizado_em": linha["executado_em"],
        "arquivos": metadados_arquivos(lista, p.get("inicio", "1900-01"),
                                       str(ctx.get("ultimo_mes_dados", "")).replace("-", ""))
        if lista is not None else {},
    }
    salvar_estado(estado, estado_path)
    return linha | {"explicacao_carta": explicacao}



# ---------------------------------------------------------------------------
# Baseline congelada (ficha v2 em diante)
# ---------------------------------------------------------------------------

RUNS = Path("runs")


def caminho_baseline(ficha_versao: str, runs_dir: Path = RUNS) -> Path:
    """runs/baseline_<ficha_versao>.json"""
    return Path(runs_dir) / f"baseline_{ficha_versao}.json"


def carregar_baseline(ficha_versao: str, runs_dir: Path = RUNS) -> dict | None:
    c = caminho_baseline(ficha_versao, runs_dir)
    return json.loads(c.read_text(encoding="utf-8")) if c.exists() else None


def avaliar_baseline(resultado: dict) -> tuple[bool, list[str]]:
    """Regra da M3. Devolve (pode criar, motivos do que faltou ou do que passou)."""
    faltou = []
    if resultado.get("nivel") != "causal_candidata":
        faltou.append(f"nível {resultado.get('nivel')} (precisa ser causal_candidata)")
    val = resultado.get("validacao") or {}
    if not val.get("ok"):
        faltou.append(f"validação semi-sintética abaixo de {val.get('taxa_minima', 0.8):.0%} das sementes "
                      f"(A {val.get('taxa_A', 0):.0%}, B {val.get('taxa_B', 0):.0%})")
    cons = resultado.get("consistencia_dr_psm") or {}
    if cons.get("avaliada") and not cons.get("consistente"):
        faltou.append(f"DR e PSM inconsistentes ({cons.get('motivo')})")
    psm = resultado.get("psm") or {}
    if psm.get("balanceou") and not val.get("psm_ok"):
        faltou.append("PSM balanceou no dado real mas não recuperou o efeito plantado em 80% das sementes")
    if faltou:
        return False, faltou
    motivo_psm = cons.get("motivo") or "PSM não avaliado"
    return True, ["nível causal_candidata", f"validação A {val.get('taxa_A'):.0%} / B {val.get('taxa_B'):.0%}",
                  f"DR × PSM: {motivo_psm}"]


def gravar_baseline(ctx: dict, runs_dir: Path = RUNS) -> dict:
    """Cria a baseline da ficha se a regra permitir e se ainda não existir (baseline é congelada)."""
    r = ctx.get("resultado") or {}
    v = ctx.get("versoes", {})
    ficha_versao = v.get("ficha_versao")
    existente = carregar_baseline(ficha_versao, runs_dir)
    if existente:
        return {"criada": False, "existente": True, "baseline": existente,
                "motivos": [f"baseline já existe (run {existente['run_id']}); não é sobrescrita"]}
    pode, motivos = avaliar_baseline(r)
    if not pode:
        return {"criada": False, "existente": False, "baseline": None, "motivos": motivos}
    psm = r.get("psm") or {}
    base = {"ficha_versao": ficha_versao, "pipeline_versao": v.get("pipeline_versao"),
            "contract_version": v.get("contract_version"), "run_id": ctx["run_id"],
            "criada_em": datetime.now().isoformat(timespec="seconds"),
            "ultimo_mes_dados": ctx.get("ultimo_mes_dados"), "hash_dados": ctx.get("hash_dados"),
            "resultado": r.get("resultado"), "efeito_dr": r.get("efeito"), "ic_inf": r.get("ic_inf"),
            "ic_sup": r.get("ic_sup"), "nivel": r.get("nivel"), "n_tratados": r.get("n_tratados"),
            "n_coortes": r.get("n_coortes"), "efeito_psm": psm.get("efeito"),
            "psm_balanceou": psm.get("balanceou"), "smd_max_depois": psm.get("smd_max_depois"),
            "validacao": r.get("validacao"), "motivos": motivos}
    c = caminho_baseline(ficha_versao, runs_dir)
    c.parent.mkdir(parents=True, exist_ok=True)
    c.write_text(json.dumps(base, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    return {"criada": True, "existente": False, "baseline": base, "motivos": motivos}
