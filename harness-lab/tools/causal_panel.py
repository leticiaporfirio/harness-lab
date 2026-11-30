"""Base causal (contrato data_products/causal_panel.yaml) a partir do Data Product município-mês.

Uso típico:
    ficha = carregar_ficha("docs/fichas/agencias_credito_v1.yaml")
    painel = build_causal_panel(municipio_mes, fechamentos, ficha)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CONTRATO = Path("data_products/causal_panel.yaml")


def carregar_ficha(caminho: str | Path) -> dict:
    """Lê a ficha congelada (YAML)."""
    return yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))


def contract_version(caminho: str | Path = CONTRATO) -> str:
    """Versão atual declarada no contrato."""
    return str(yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))["contract_version"])


def versoes_suportadas(caminho: str | Path = CONTRATO) -> list[str]:
    """Versões do contrato aceitas pelo validador."""
    d = yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))
    return [str(v) for v in d.get("versoes_suportadas", [d["contract_version"]])]


def passo_meses(ficha: dict) -> int:
    """Meses por período do painel: 1 (mensal) ou 3 (trimestral)."""
    return 3 if ficha["decisoes"].get("coortes", {}).get("frequencia", "mensal") == "trimestral" else 1


def meses_entre(a: pd.Series, b: pd.Series | pd.Timestamp) -> pd.Series:
    """Diferença em meses de calendário (a - b)."""
    a = pd.to_datetime(a)
    b = pd.to_datetime(b)
    return (a.dt.year - b.dt.year) * 12 + (a.dt.month - b.dt.month) if isinstance(b, pd.Series) \
        else (a.dt.year - b.year) * 12 + (a.dt.month - b.month)


def _inclinacao(y: np.ndarray, t: np.ndarray) -> float:
    if len(y) < 2 or np.all(t == t[0]):
        return np.nan
    t = t - t.mean()
    return float((t * (y - y.mean())).sum() / (t * t).sum())


def build_causal_panel(municipio_mes: pd.DataFrame, fechamentos: pd.DataFrame,
                       ficha: dict) -> pd.DataFrame:
    """Monta o painel unidade-mês com tratamento absorvente, tempo relativo e covariáveis pré.

    - Grade completa: unidades x meses que existem no Data Product (mês sem arquivo fica fora).
    - Município sem linha no mês = sem agência: saldos 0 (`qa_zero_construcao = 1`), conforme a
      regra `zero_por_construcao` da ficha.
    - `first_treat` = primeiro fechamento a partir de `tratamento.inicio_tratamentos` (só o primeiro).
    - `x_*` usam só `covariaveis.periodo` e são constantes por unidade.
    """
    dec = ficha["decisoes"]
    ref_eleg = pd.Timestamp(dec["populacao_elegivel"]["mes_referencia"])
    min_ag = int(dec["populacao_elegivel"].get("min_agencias", 1))
    ini_trat = pd.Timestamp(dec["tratamento"]["inicio_tratamentos"])
    cov_ini = pd.Timestamp(ficha["covariaveis"]["periodo"]["inicio"])
    cov_fim = pd.Timestamp(ficha["covariaveis"]["periodo"]["fim"])
    origem_y = {dec["resultado_principal"]["valor"]: dec["resultado_principal"]["coluna_origem"],
                **dec["resultados_secundarios"].get("colunas_origem", {})}

    mm = municipio_mes.copy()
    mm["periodo"] = pd.to_datetime(mm["periodo"])
    mm["CODMUN_IBGE"] = mm["CODMUN_IBGE"].astype(str)
    periodos = sorted(mm["periodo"].unique())
    unidades = sorted(mm["CODMUN_IBGE"].unique())

    grade = pd.MultiIndex.from_product([unidades, periodos], names=["CODMUN_IBGE", "periodo"])
    p = mm.set_index(["CODMUN_IBGE", "periodo"]).reindex(grade).reset_index()
    faltou = p["n_agencias"].isna()
    p["qa_zero_construcao"] = faltou.astype(int)
    extras = [c for c in ("dep_vista", "poupanca", "dep_prazo") if c in mm.columns]
    saldos = ["n_agencias", "n_instituicoes", *sorted(set(origem_y.values()) | set(extras))]
    p[saldos] = p[saldos].fillna(0)
    p["qa_nao_reporte"] = p["qa_nao_reporte"].fillna(0).astype(int)
    nomes = mm.groupby("CODMUN_IBGE")[["MUNICIPIO", "UF"]].last()
    p = p.drop(columns=["MUNICIPIO", "UF"]).join(nomes, on="CODMUN_IBGE")

    # Lacuna interna: linha criada entre duas linhas observadas da mesma unidade
    obs = p.loc[~faltou].groupby("CODMUN_IBGE")["periodo"].agg(["min", "max"])
    p = p.join(obs, on="CODMUN_IBGE")
    p["qa_lacuna_interna"] = (faltou & (p["periodo"] > p["min"]) & (p["periodo"] < p["max"])).astype(int)
    p = p.drop(columns=["min", "max"])

    # Elegibilidade
    na_ref = mm[(mm["periodo"] == ref_eleg) & (mm["n_agencias"] >= min_ag)]["CODMUN_IBGE"]
    p["eligible"] = p["CODMUN_IBGE"].isin(set(na_ref)).astype(int)

    # Tratamento: primeiro fechamento a partir de ini_trat
    fe = fechamentos.copy()
    fe["periodo"] = pd.to_datetime(fe["periodo"])
    fe["CODMUN_IBGE"] = fe["CODMUN_IBGE"].astype(str)
    first = fe[fe["periodo"] >= ini_trat].groupby("CODMUN_IBGE")["periodo"].min()
    antes = set(fe.loc[fe["periodo"] < ini_trat, "CODMUN_IBGE"])
    p["first_treat"] = p["CODMUN_IBGE"].map(first)
    p["treated"] = (p["first_treat"].notna() & (p["periodo"] >= p["first_treat"])).astype(int)
    rel = meses_entre(p["periodo"], p["first_treat"])
    p["rel_time"] = rel.where(p["first_treat"].notna()).astype("Int64")
    p["qa_fechamento_antes_tratamento"] = p["CODMUN_IBGE"].isin(antes).astype(int)

    # Resultados
    for y, col in origem_y.items():
        p[y] = np.log1p(p[col].astype(float).clip(lower=0))

    y_princ = dec["resultado_principal"]["valor"]
    if ficha["covariaveis"].get("tipo", "fixas_periodo") == "moveis_12m":
        # Covariáveis móveis: o valor do mês t usa só os 12 meses que terminam em t
        p = _covariaveis_moveis(p, origem_y[y_princ])
    else:
        # Covariáveis fixas, só no período de covariáveis
        pre = p[(p["periodo"] >= cov_ini) & (p["periodo"] <= cov_fim)].copy()
        pre["_t"] = meses_entre(pre["periodo"], cov_ini).astype(float)
        cred_col = origem_y[y_princ]
        x = pre.groupby("CODMUN_IBGE").agg(x_porte=(cred_col, "mean"),
                                           x_n_instituicoes=("n_instituicoes", "mean"))
        x["x_porte"] = np.log1p(x["x_porte"])
        x["x_tendencia_credito"] = pre.groupby("CODMUN_IBGE").apply(
            lambda g: _inclinacao(g[y_princ].to_numpy(), g["_t"].to_numpy()), include_groups=False)
        p = p.join(x, on="CODMUN_IBGE")
        p["qa_x_ultimo_mes"] = pre["periodo"].max() if len(pre) else pd.NaT

    if dec.get("coortes", {}).get("frequencia", "mensal") == "trimestral":
        p = _agregar_trimestre(p, saldos, origem_y)

    if dec["populacao_elegivel"].get("excluir_sem_agencia", False):
        zerou = p.groupby("CODMUN_IBGE")["qa_zero_construcao"].transform("max") == 1
        p["qa_excluido_sem_agencia"] = (zerou & (p["eligible"] == 1)).astype(int)
        p.loc[zerou, "eligible"] = 0

    p["contract_version"] = str(ficha.get("contract_version", ""))
    p = p.rename(columns={"CODMUN_IBGE": "unit_id", "periodo": "period"})
    nucleo = ["unit_id", "period", "eligible", "first_treat", "treated", "rel_time"]
    ys = sorted(c for c in p.columns if c.startswith("y_"))
    xs = sorted(c for c in p.columns if c.startswith("x_"))
    qas = sorted(c for c in p.columns if c.startswith("qa_"))
    resto = ["MUNICIPIO", "UF", *saldos]
    return (p[nucleo + ys + xs + qas + resto + ["contract_version"]]
            .sort_values(["unit_id", "period"]).reset_index(drop=True))


def _covariaveis_moveis(p: pd.DataFrame, cred_col: str) -> pd.DataFrame:
    """x_* móveis de 12 meses calendário terminando no próprio mês (só passado e presente).

    Na estimação, o valor usado é o do período base (antes da coorte), então nunca há dado
    pós-tratamento nas covariáveis.
    """
    meses = pd.date_range(p["periodo"].min(), p["periodo"].max(), freq="MS")
    partes = []
    for cod, g in p.groupby("CODMUN_IBGE", sort=True):
        g = g.set_index("periodo").reindex(meses)
        lc = np.log1p(g[cred_col].astype(float).clip(lower=0))
        ld = np.log1p(g["dep_vista"].astype(float).clip(lower=0)) if "dep_vista" in g else lc * np.nan
        dep = sum(g[c].astype(float) for c in ("dep_vista", "poupanca", "dep_prazo") if c in g)
        razao = (g[cred_col].astype(float) / dep.where(dep > 0)) if isinstance(dep, pd.Series) else lc * np.nan
        tt = pd.Series(np.arange(len(meses), dtype=float), index=meses).where(lc.notna())
        r = dict(min_periods=6)
        x = pd.DataFrame(index=meses)
        x["x_log_credito_pre"] = lc.rolling(12, **r).mean()
        x["x_tend_credito_pre"] = lc.rolling(12, **r).cov(tt) / tt.rolling(12, **r).var()
        x["x_log_dep_vista_pre"] = ld.rolling(12, **r).mean()
        x["x_razao_cred_dep_pre"] = razao.rolling(12, **r).mean()
        x["x_n_agencias_pre"] = g["n_agencias"].astype(float)
        x["x_n_instituicoes_pre"] = g["n_instituicoes"].astype(float)
        x["CODMUN_IBGE"] = cod
        partes.append(x.rename_axis("periodo").reset_index())
    xs = pd.concat(partes, ignore_index=True)
    out = p.merge(xs, on=["CODMUN_IBGE", "periodo"], how="left")
    out["qa_x_ultimo_mes"] = out["periodo"]
    return out


def _agregar_trimestre(p: pd.DataFrame, saldos: list[str], origem_y: dict) -> pd.DataFrame:
    """Município-mês → município-trimestre. Saldos: média dos meses com dado; contagens e
    covariáveis móveis: valor do último mês do trimestre; flags: máximo. `first_treat` vai para o
    início do trimestre do primeiro fechamento e `rel_time` continua em meses (múltiplo de 3)."""
    q = p.copy()
    q["trimestre"] = q["periodo"].dt.to_period("Q").dt.start_time
    q = q.sort_values(["CODMUN_IBGE", "periodo"])
    valores = [c for c in ("credito", "dep_vista", "poupanca", "dep_prazo") if c in q.columns]
    ultimos = [c for c in q.columns if c.startswith("x_")] + ["n_agencias", "n_instituicoes", "qa_x_ultimo_mes"]
    flags = [c for c in q.columns if c.startswith("qa_") and c != "qa_x_ultimo_mes"]
    fixos = ["eligible", "MUNICIPIO", "UF", "first_treat"]
    agg = {**{c: "mean" for c in valores}, **{c: "last" for c in ultimos},
           **{c: "max" for c in flags}, **{c: "first" for c in fixos}}
    t = q.groupby(["CODMUN_IBGE", "trimestre"]).agg(agg).reset_index().rename(columns={"trimestre": "periodo"})
    t["first_treat"] = pd.to_datetime(t["first_treat"]).dt.to_period("Q").dt.start_time
    t["treated"] = (t["first_treat"].notna() & (t["periodo"] >= t["first_treat"])).astype(int)
    rel = meses_entre(t["periodo"], t["first_treat"])
    t["rel_time"] = rel.where(t["first_treat"].notna()).astype("Int64")
    for y, col in origem_y.items():
        t[y] = np.log1p(t[col].astype(float).clip(lower=0))
    return t


def resumo_painel(painel: pd.DataFrame) -> dict:
    """Contagens para o log (sem dados linha a linha)."""
    el = painel[painel["eligible"] == 1]
    unid = el.groupby("unit_id").agg(first_treat=("first_treat", "first"),
                                     zero=("qa_zero_construcao", "max"),
                                     zero_fim=("qa_zero_construcao", "last"))
    tratados = unid[unid["first_treat"].notna()]
    return {
        "unidades": int(painel["unit_id"].nunique()),
        "elegiveis": int(len(unid)),
        "tratados": int(len(tratados)),
        "nunca_tratados": int(unid["first_treat"].isna().sum()),
        "coortes": int(tratados["first_treat"].nunique()),
        "periodos": int(painel["period"].nunique()),
        "municipios_sem_agencia_em_algum_mes": int(unid["zero"].sum()),
        "municipios_sem_agencia_no_fim": int(unid["zero_fim"].sum()),
        "tratados_que_ficaram_sem_agencia": int(
            el[el["treated"] == 1].groupby("unit_id")["qa_zero_construcao"].max().sum()),
        "linhas_zero_construcao": int(el["qa_zero_construcao"].sum()),
        "elegiveis_com_fechamento_antes_tratamento": int(
            el.groupby("unit_id")["qa_fechamento_antes_tratamento"].max().sum()),
    }
