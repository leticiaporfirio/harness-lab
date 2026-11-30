"""Tools de dados da ESTBAN (Banco Central do Brasil).

Baixa, lê e agrega a Estatística Bancária Mensal por agência.
Fonte pública: https://www.bcb.gov.br/estatisticas/estatisticabancariamunicipios

Formato verificado no arquivo 202608_ESTBAN_AG.CSV (nov/2026):
    - zip com um CSV dentro
    - Latin-1, separador ';'
    - 2 linhas de texto antes do cabeçalho
    - cabeçalho começa com '#DATA_BASE'
    - AGENCIA vem com apóstrofo na frente: '00000000517569
    - algumas colunas somam vários verbetes: 'VERBETE_401_... + ... + VERBETE_419_...'

Publicação (Comunicado BCB 44.132/2025): os meses saem em blocos trimestrais,
cerca de 2 meses depois do fim do trimestre.

Uso:
    uv run python -m tools.estban --inicio 2024-01 --fim 2026-08
    uv run python -m tools.estban --inicio 2024-01 --fim 2026-08 --uf PE
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

BASE = "https://www.bcb.gov.br"
API_LISTA = (
    BASE
    + "/api/servico/sitebcb/Documentos/byListGuid"
    "?tronco=estatisticas&guidLista=f6391806-fd85-43af-acf1-c86d5b8dd6df"
    "&ordem=DataDocumento%20desc&pasta={pasta}"
)
RAW_DIR = Path("data/raw/estban")
PROCESSED_DIR = Path("data/processed")

# Colunas de saldo usadas no caso de agências (nomes curtos gerados por short_name)
COLS_CASO = {
    "v160": "credito",          # VERBETE_160_OPERACOES_DE_CREDITO
    "v401_419": "dep_vista",    # soma dos verbetes 401 a 419 (depósitos à vista)
    "v420": "poupanca",         # VERBETE_420_DEPOSITOS_DE_POUPANCA
    "v432": "dep_prazo",        # VERBETE_432_DEPOSITOS_A_PRAZO
}


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------

def list_files(level: str = "agencia") -> pd.DataFrame:
    """Lista os arquivos publicados (ref AAAAMM, url, tamanho, data de publicação)."""
    if level not in {"agencia", "municipio"}:
        raise ValueError("level deve ser 'agencia' ou 'municipio'")
    req = urllib.request.Request(
        API_LISTA.format(pasta=level), headers={"User-Agent": "harness-lab"}
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        itens = json.load(resp)["conteudo"]
    df = pd.DataFrame(itens)
    df["ref"] = df["Nome"].str.slice(0, 6)
    df["url"] = BASE + df["Url"]
    return df[["ref", "url", "Tamanho", "DataPublicacao"]].sort_values("ref")


def download(ref: str, level: str = "agencia", lista: pd.DataFrame | None = None,
             cache_dir: Path = RAW_DIR) -> Path:
    """Baixa o arquivo do mês `ref` (AAAAMM). Não baixa de novo se já existe."""
    lista = list_files(level) if lista is None else lista
    linha = lista[lista["ref"] == ref]
    if linha.empty:
        raise FileNotFoundError(f"Mês {ref} não publicado para '{level}'")
    url = linha["url"].iloc[0]
    destino = cache_dir / level / Path(url).name
    if destino.exists() and destino.stat().st_size > 0:
        return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "harness-lab"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        destino.write_bytes(resp.read())
    return destino


# ---------------------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------------------

def short_name(col: str) -> str:
    """'VERBETE_160_OPERACOES_DE_CREDITO' -> 'v160'; soma de verbetes -> 'v401_419'."""
    codigos = re.findall(r"VERBETE_(\d+)", col)
    if not codigos:
        return col.lstrip("#").strip().upper()
    if len(codigos) == 1:
        return f"v{codigos[0]}"
    return f"v{codigos[0]}_{codigos[-1]}"


def _abrir_csv(path: Path):
    """Devolve um arquivo aberto do CSV, esteja ele zipado ou não (o BCB já serviu
    CSV puro com nome .zip)."""
    if zipfile.is_zipfile(path):
        zf = zipfile.ZipFile(path)
        nome = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        return zf.open(nome)
    return open(path, "rb")


def read_agencia(path: Path, uf: str | None = None) -> tuple[pd.DataFrame, dict]:
    """Lê um arquivo por agência. Devolve (dados, dicionário nome_curto -> nome_original)."""
    with _abrir_csv(path) as fh:
        df = pd.read_csv(
            fh, sep=";", encoding="latin-1", skiprows=2,
            dtype={"CNPJ": str, "AGENCIA": str, "CODMUN": str, "CODMUN_IBGE": str},
        )
    originais = list(df.columns)
    curtos = [short_name(c) for c in originais]
    if len(set(curtos)) != len(curtos):
        raise ValueError("Nomes curtos repetidos: layout inesperado, revisar short_name")
    df.columns = curtos
    dicionario = dict(zip(curtos, originais))

    obrigatorias = {"DATA_BASE", "UF", "CODMUN_IBGE", "MUNICIPIO", "CNPJ", "AGENCIA", "v160"}
    faltando = obrigatorias - set(df.columns)
    if faltando:
        raise ValueError(f"Colunas obrigatórias ausentes: {sorted(faltando)}")

    df["AGENCIA"] = df["AGENCIA"].str.lstrip("'")
    df["periodo"] = pd.to_datetime(df["DATA_BASE"].astype(str), format="%Y%m")
    if uf:
        df = df[df["UF"] == uf.upper()]
    return df, dicionario


# ---------------------------------------------------------------------------
# Qualidade e agregação
# ---------------------------------------------------------------------------

def flag_nonreport(df: pd.DataFrame) -> pd.DataFrame:
    """Marca instituição-mês em que TODAS as contas de TODAS as agências são zero.

    Isso aparece como 'colapso' do crédito seguido de recuperação e não pode ser
    confundido com fechamento de agência.
    """
    verbetes = [c for c in df.columns if c.startswith("v")]
    tot = (
        df.assign(_abs=df[verbetes].abs().sum(axis=1))
        .groupby(["periodo", "CNPJ"])["_abs"].sum()
        .rename("soma_abs").reset_index()
    )
    tot["qa_nao_reporte"] = (tot["soma_abs"] == 0).astype(int)
    return df.merge(tot[["periodo", "CNPJ", "qa_nao_reporte"]], on=["periodo", "CNPJ"])


def build_municipio_mes(df: pd.DataFrame) -> pd.DataFrame:
    """Agrega para município-mês. Agências de instituições sem reporte no mês não contam."""
    base = df[df["qa_nao_reporte"] == 0].copy()
    base["agencia_id"] = base["CNPJ"] + "-" + base["AGENCIA"]
    cols = {k: v for k, v in COLS_CASO.items() if k in base.columns}
    agg = (
        base.groupby(["periodo", "CODMUN_IBGE", "UF", "MUNICIPIO"])
        .agg(n_agencias=("agencia_id", "nunique"),
             n_instituicoes=("CNPJ", "nunique"),
             **{nome: (col, "sum") for col, nome in cols.items()})
        .reset_index()
    )
    nr = (
        df.groupby(["periodo", "CODMUN_IBGE"])["qa_nao_reporte"].max()
        .rename("qa_nao_reporte").reset_index()
    )
    return agg.merge(nr, on=["periodo", "CODMUN_IBGE"], how="left")


def detect_closures(df: pd.DataFrame) -> pd.DataFrame:
    """Agência presente no mês anterior e ausente no mês atual = candidata a fechamento.

    Meses em que a instituição não reportou não geram fechamento. Isto é uma
    HIPÓTESE operacional (desaparecer do arquivo = fechar) a ser validada.
    """
    base = df[df["qa_nao_reporte"] == 0][["periodo", "CODMUN_IBGE", "CNPJ", "AGENCIA"]]
    meses = sorted(df["periodo"].unique())
    nr = df.loc[df["qa_nao_reporte"] == 1, ["periodo", "CNPJ"]].drop_duplicates()
    nr_set = set(map(tuple, nr.to_numpy()))
    eventos = []
    for anterior, atual in zip(meses[:-1], meses[1:]):
        a = base[base["periodo"] == anterior].set_index(["CNPJ", "AGENCIA"])
        b = base[base["periodo"] == atual].set_index(["CNPJ", "AGENCIA"])
        sumiram = a.index.difference(b.index)
        for cnpj, agencia in sumiram:
            if (atual, cnpj) in nr_set:
                continue
            eventos.append({"periodo": atual, "CNPJ": cnpj, "AGENCIA": agencia,
                            "CODMUN_IBGE": a.loc[(cnpj, agencia), "CODMUN_IBGE"]})
    return pd.DataFrame(eventos, columns=["periodo", "CNPJ", "AGENCIA", "CODMUN_IBGE"])


# ---------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------

def hash_arquivos(caminhos: list[Path]) -> str:
    """SHA-256 do conjunto de arquivos brutos (ordem por nome, conteúdo de cada arquivo).

    Muda quando o BCB republica qualquer mês já usado, mesmo sem mês novo.
    """
    total = hashlib.sha256()
    for caminho in sorted(caminhos, key=lambda c: Path(c).name):
        total.update(Path(caminho).name.encode("utf-8"))
        total.update(hashlib.sha256(Path(caminho).read_bytes()).digest())
    return total.hexdigest()


def _meses(inicio: str, fim: str) -> list[str]:
    return [p.strftime("%Y%m") for p in pd.period_range(inicio, fim, freq="M")]


def run(inicio: str, fim: str, uf: str | None = None) -> dict:
    lista = list_files("agencia")
    partes, dicionario, faltando = [], {}, []
    for ref in _meses(inicio, fim):
        try:
            path = download(ref, "agencia", lista)
        except FileNotFoundError:
            faltando.append(ref)
            continue
        df, dic = read_agencia(path, uf)
        partes.append(df)
        dicionario.update(dic)
        print(f"{ref}: {len(df):>6} agências")
    agencia = flag_nonreport(pd.concat(partes, ignore_index=True))
    municipio = build_municipio_mes(agencia)
    fechamentos = detect_closures(agencia)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    sufixo = f"_{uf.lower()}" if uf else ""
    agencia.to_csv(PROCESSED_DIR / f"estban_agencia_mes{sufixo}.csv.gz", index=False)
    municipio.to_csv(PROCESSED_DIR / f"dp_estban_municipio_mes{sufixo}.csv.gz", index=False)
    fechamentos.to_csv(PROCESSED_DIR / f"fechamentos{sufixo}.csv", index=False)
    (PROCESSED_DIR / "estban_dicionario.json").write_text(
        json.dumps(dicionario, ensure_ascii=False, indent=2), encoding="utf-8")

    resumo = {
        "meses_lidos": len(partes),
        "meses_nao_publicados": faltando,
        "linhas_agencia_mes": len(agencia),
        "municipios": int(municipio["CODMUN_IBGE"].nunique()),
        "instituicao_mes_sem_reporte": int(
            agencia.groupby(["periodo", "CNPJ"])["qa_nao_reporte"].max().sum()),
        "fechamentos_candidatos": len(fechamentos),
        "municipios_com_fechamento": int(fechamentos["CODMUN_IBGE"].nunique()),
    }
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    return resumo


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Baixa e agrega a ESTBAN por agência.")
    p.add_argument("--inicio", required=True, help="AAAA-MM")
    p.add_argument("--fim", required=True, help="AAAA-MM")
    p.add_argument("--uf", default=None, help="Filtra uma UF, ex.: PE")
    a = p.parse_args()
    run(a.inicio, a.fim, a.uf)
