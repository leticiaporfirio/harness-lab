"""Etapas reais do workflow `impacto_fechamento_agencias`.

Cada etapa recebe o `ctx` (dicionário compartilhado), lê o que precisa dele, grava o que
produz nele e devolve um `ResultadoEtapa` só com contagens e resumos (nunca dados linha a linha).
"""

from __future__ import annotations

import pandas as pd

from tools import estban
from workflows.tipos import Decisao, ResultadoEtapa


def resolver_fim(fim: str, lista: pd.DataFrame) -> str:
    """Converte `fim` em AAAA-MM. `ultimo` = último mês publicado na listagem do BCB."""
    if fim == "ultimo":
        ref = str(lista["ref"].max())
        return f"{ref[:4]}-{ref[4:]}"
    return fim


# ---------------------------------------------------------------------------
# Parte A — Historiador
# ---------------------------------------------------------------------------

def baixar_dados(ctx: dict) -> ResultadoEtapa:
    """Lista os arquivos publicados, baixa o intervalo pedido e lê a UF."""
    p = ctx["params"]
    lista = ctx.get("lista")
    if lista is None:
        lista = estban.list_files("agencia")
    ctx["lista"] = lista
    fim = resolver_fim(p["fim"], lista)
    ctx["fim_resolvido"] = fim
    partes, caminhos, faltando, vazios = [], [], [], []
    for ref in estban._meses(p["inicio"], fim):
        try:
            caminho = estban.download(ref, "agencia", lista)
        except FileNotFoundError:
            faltando.append(ref)
            continue
        caminhos.append(caminho)
        df, _ = estban.read_agencia(caminho)
        if df.empty:
            vazios.append(f"{ref[:4]}-{ref[4:]}")
            continue
        if p.get("uf"):
            df = df[df["UF"] == p["uf"].upper()]
        partes.append(df)
    if not partes:
        raise RuntimeError("Nenhum mês com dados no intervalo pedido.")
    ctx["agencia_bruta"] = pd.concat(partes, ignore_index=True)
    ctx["arquivos_brutos"] = caminhos
    ctx["meses_vazios"] = vazios
    hash_dados = estban.hash_arquivos(caminhos)
    ctx["hash_dados"] = hash_dados
    ultimo = max(r for r in estban._meses(p["inicio"], fim) if r not in faltando)
    ctx["ultimo_mes_dados"] = f"{ultimo[:4]}-{ultimo[4:]}"
    decisoes = [Decisao("fato", f"Intervalo {p['inicio']} a {fim}, UF {p.get('uf') or 'todas'}.")]
    if vazios:
        decisoes.append(Decisao(
            "fato", f"Arquivo(s) publicado(s) sem linhas de dados: {', '.join(vazios)}. "
            "Esses meses ficam fora do painel."))
    status = "aviso" if (faltando or vazios) else "ok"
    return ResultadoEtapa(
        status,
        f"{len(caminhos)} arquivos mensais disponíveis; {len(partes)} com dados.",
        saidas={"ultimo_mes_dados": ctx["ultimo_mes_dados"], "hash_dados": hash_dados},
        metricas={"meses_baixados": len(caminhos), "meses_nao_publicados": len(faltando),
                  "meses_vazios": len(vazios), "linhas_agencia_mes": len(ctx["agencia_bruta"])},
        decisoes=decisoes,
    )


def qualidade_dados(ctx: dict) -> ResultadoEtapa:
    """Marca instituição-mês sem reporte (flag_nonreport)."""
    ag = estban.flag_nonreport(ctx["agencia_bruta"])
    ctx["agencia"] = ag
    inst_mes = ag.groupby(["periodo", "CNPJ"])["qa_nao_reporte"].max()
    n_nr = int(inst_mes.sum())
    n_inst = int(inst_mes[inst_mes == 1].reset_index()["CNPJ"].nunique())
    dup = int(ag.duplicated(["periodo", "CNPJ", "AGENCIA"]).sum())
    decisoes = [Decisao("fato", "Instituição-mês sem reporte marcada; não vira fechamento.")]
    if n_nr:
        decisoes.append(Decisao(
            "hipotese", "Fechamento real durante janela de não-reporte não é detectado."))
    if dup:
        decisoes.append(Decisao("fato", f"{dup} agência-mês duplicadas."))
    return ResultadoEtapa(
        "aviso" if (n_nr or dup) else "ok",
        f"{n_nr} instituição-mês sem reporte ({n_inst} instituições).",
        metricas={"instituicao_mes_sem_reporte": n_nr, "instituicoes_com_nao_reporte": n_inst,
                  "agencia_mes_duplicadas": dup, "meses_vazios": len(ctx.get("meses_vazios", []))},
        decisoes=decisoes,
    )


def construir_dp(ctx: dict) -> ResultadoEtapa:
    """Agrega para município-mês (dp_estban_municipio_mes)."""
    mm = estban.build_municipio_mes(ctx["agencia"])
    ctx["municipio_mes"] = mm
    return ResultadoEtapa(
        "ok",
        "dp_estban_municipio_mes construído.",
        saidas={"data_product": "dp_estban_municipio_mes", "hash_dados": ctx.get("hash_dados")},
        metricas={"municipios": int(mm["CODMUN_IBGE"].nunique()),
                  "meses": int(mm["periodo"].nunique()), "linhas": len(mm)},
    )


def definir_tratamento(ctx: dict) -> ResultadoEtapa:
    """Detecta fechamentos (detect_closures)."""
    fe = estban.detect_closures(ctx["agencia"])
    ctx["fechamentos"] = fe
    por_mes = fe.groupby("periodo")["CODMUN_IBGE"].nunique()
    return ResultadoEtapa(
        "ok",
        f"{len(fe)} fechamentos candidatos em {fe['CODMUN_IBGE'].nunique()} municípios.",
        metricas={"fechamentos": len(fe),
                  "municipios_com_fechamento": int(fe["CODMUN_IBGE"].nunique()),
                  "meses_com_fechamento": int(por_mes.size),
                  "max_municipios_com_fechamento_no_mes": int(por_mes.max()) if len(por_mes) else 0},
        decisoes=[Decisao("hipotese",
                          "Desaparecimento da agência do arquivo equivale a fechamento físico.")],
    )
