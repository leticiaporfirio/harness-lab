"""Gate de contrato da base causal. Uma função por regra; cada uma devolve um dicionário
{"regra", "ok", "detalhe"}. `validar` roda todas.

Gate que falha não para o pipeline: o resultado sai como `inconclusivo`, com o motivo.
"""

from __future__ import annotations

import pandas as pd

from tools.causal_panel import passo_meses, versoes_suportadas


def _r(regra: str, ok: bool, detalhe: str) -> dict:
    return {"regra": regra, "ok": bool(ok), "detalhe": detalhe}


def _elegiveis(painel: pd.DataFrame) -> pd.DataFrame:
    return painel[painel["eligible"] == 1] if "eligible" in painel.columns else painel


def regra_chave_unica(painel: pd.DataFrame) -> dict:
    """Falha quando há (unit_id, period) duplicado."""
    n = int(painel.duplicated(["unit_id", "period"]).sum())
    return _r("chave_unica", n == 0, f"{n} chaves duplicadas")


def regra_tratamento_absorvente(painel: pd.DataFrame) -> dict:
    """Falha quando `treated` volta de 1 para 0 em alguma unidade."""
    p = painel.sort_values(["unit_id", "period"])
    volta = p.groupby("unit_id")["treated"].diff() < 0
    n = int(p.loc[volta, "unit_id"].nunique())
    return _r("tratamento_absorvente", n == 0, f"{n} unidades com treated 1→0")


def regra_covariavel_pre(painel: pd.DataFrame, ficha: dict) -> dict:
    """Falha quando alguma x_* usa mês posterior ao período de covariáveis ou varia no tempo."""
    fim = pd.Timestamp(ficha["covariaveis"]["periodo"]["fim"])
    xs = [c for c in painel.columns if c.startswith("x_")]
    if not xs:
        return _r("covariavel_pre", True, "sem covariáveis x_*")
    if "qa_x_ultimo_mes" not in painel.columns or painel["qa_x_ultimo_mes"].isna().any():
        return _r("covariavel_pre", False, "qa_x_ultimo_mes ausente: não dá para provar que x_* é pré")
    if ficha["covariaveis"].get("tipo", "fixas_periodo") == "moveis_12m":
        passo = passo_meses(ficha)
        limite = pd.to_datetime(painel["period"]) + pd.DateOffset(months=passo)
        n = int((pd.to_datetime(painel["qa_x_ultimo_mes"]) >= limite).sum())
        return _r("covariavel_pre", n == 0,
                  f"{n} linhas com x_* usando mês posterior ao fim do próprio período" if n else
                  "x_* móveis: cada linha usa só meses até o fim do próprio período")
    ultimo = pd.to_datetime(painel["qa_x_ultimo_mes"]).max()
    if ultimo > fim:
        return _r("covariavel_pre", False,
                  f"x_* usa dados até {ultimo:%Y-%m}, depois do fim do período de covariáveis ({fim:%Y-%m})")
    variam = [c for c in xs if (painel.groupby("unit_id")[c].nunique(dropna=False) > 1).any()]
    if variam:
        return _r("covariavel_pre", False, f"covariáveis variam no tempo: {variam}")
    return _r("covariavel_pre", True, f"x_* calculadas até {ultimo:%Y-%m}")


def regra_comparacao_por_coorte(painel: pd.DataFrame) -> dict:
    """Falha quando alguma coorte não tem unidade ainda não tratada (ou nunca tratada) no início."""
    el = _elegiveis(painel)
    ft = el.groupby("unit_id")["first_treat"].first()
    coortes = sorted(ft.dropna().unique())
    sem = [pd.Timestamp(g).strftime("%Y-%m") for g in coortes
           if not ((ft.isna()) | (ft > g)).any()]
    return _r("comparacao_por_coorte", not sem,
              f"{len(coortes)} coortes; sem comparação: {sem}" if sem else f"{len(coortes)} coortes com comparação")


def regra_periodo_pre_minimo(painel: pd.DataFrame, ficha: dict) -> dict:
    """Falha quando algum tratado tem menos meses pré (com dado) que o mínimo da ficha."""
    minimo = int(ficha["decisoes"]["periodo_pre_minimo"]["valor"])
    passo = passo_meses(ficha)
    el = _elegiveis(painel)
    trat = el[el["first_treat"].notna()]
    pre = (trat["period"] < trat["first_treat"]).groupby(trat["unit_id"]).sum() * passo  # em meses
    curtos = int((pre < minimo).sum())
    menor = int(pre.min()) if len(pre) else 0
    return _r("periodo_pre_minimo", curtos == 0,
              f"{curtos} tratados com menos de {minimo} meses pré (menor: {menor})")


def regra_zero_construcao(painel: pd.DataFrame, ficha: dict) -> dict:
    """Falha quando há resultado zero e a ficha não tem regra para zero por construção."""
    regra = (ficha["decisoes"].get("zero_por_construcao") or {}).get("regra")
    ys = [c for c in painel.columns if c.startswith("y_")]
    el = _elegiveis(painel)
    n_zero = int((el[ys] == 0).any(axis=1).sum()) if ys else 0
    if n_zero and not regra:
        return _r("zero_construcao", False, f"{n_zero} linhas com resultado zero e ficha sem regra")
    return _r("zero_construcao", True, f"{n_zero} linhas com resultado zero; regra da ficha: {regra}")


def regra_versao_contrato(painel: pd.DataFrame, esperado: str | None = None) -> dict:
    """Falha quando `contract_version` está ausente, difere da esperada (a da ficha) ou não é
    suportada pelo contrato."""
    suportadas = versoes_suportadas()
    esperado = esperado or suportadas[-1]
    if "contract_version" not in painel.columns:
        return _r("versao_contrato", False, "coluna contract_version ausente")
    versoes = sorted(set(painel["contract_version"].astype(str)))
    ok = versoes == [esperado] and esperado in suportadas
    return _r("versao_contrato", ok, f"painel {versoes}, esperada {esperado}, suportadas {suportadas}")


def validar(painel: pd.DataFrame, ficha: dict, esperado: str | None = None) -> dict:
    """Roda todas as regras. Devolve {"ok", "regras", "falhas"}."""
    regras = [
        regra_chave_unica(painel),
        regra_tratamento_absorvente(painel),
        regra_covariavel_pre(painel, ficha),
        regra_comparacao_por_coorte(painel),
        regra_periodo_pre_minimo(painel, ficha),
        regra_zero_construcao(painel, ficha),
        regra_versao_contrato(painel, esperado or str(ficha.get("contract_version", "")) or None),
    ]
    falhas = [r for r in regras if not r["ok"]]
    return {"ok": not falhas, "regras": regras, "falhas": falhas}
