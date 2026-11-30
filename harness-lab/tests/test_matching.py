"""M2b: pareamento por coorte, gate de balanceamento e estimação empilhada."""

import numpy as np
import pandas as pd
import pytest

from tools import matching
from tools.causal_panel import carregar_ficha

FICHA_V2 = carregar_ficha("docs/fichas/agencias_credito_v2.yaml")
COVS = ["x_log_credito_pre", "x_tend_credito_pre"]


def painel_selecao(n=400, seed=0, efeito=-0.2):
    """Painel trimestral com seleção conhecida: quem tem x1 e x2 altos tende a ser tratado."""
    rng = np.random.default_rng(seed)
    periodos = pd.date_range("2019-01-01", "2024-10-01", freq="QS")
    coortes = [pd.Timestamp("2021-04-01"), pd.Timestamp("2022-04-01")]
    linhas = []
    for i in range(n):
        x1, x2 = rng.normal(), rng.normal()
        prob = 1 / (1 + np.exp(-(1.0 * x1 + 0.5 * x2 - 2.5)))
        g = coortes[i % 2] if rng.random() < prob else pd.NaT
        for k, per in enumerate(periodos):
            d = (not pd.isna(g)) and per >= g
            y = 10 + x1 + 0.01 * k * (1 + x1) + rng.normal(0, 0.03) + (efeito if d else 0)
            linhas.append((f"U{i:03d}", per, 1, g, y, x1, x2, per + pd.DateOffset(months=2)))
    p = pd.DataFrame(linhas, columns=["unit_id", "period", "eligible", "first_treat", "y_log_credito",
                                      "x_log_credito_pre", "x_tend_credito_pre", "qa_x_ultimo_mes"])
    p["treated"] = (p["first_treat"].notna() & (p["period"] >= p["first_treat"])).astype(int)
    return p


def cfg(**kw):
    c = matching.config_psm(FICHA_V2) | {"covariaveis": COVS}
    return c | kw


@pytest.fixture(scope="module")
def painel():
    return painel_selecao()


def test_covariaveis_nunca_posteriores_a_coorte(painel):
    g = pd.Timestamp("2022-04-01")
    x = matching.covariaveis_coorte(painel, g, COVS, 3)
    assert (pd.to_datetime(x["qa_x_ultimo_mes"]) < g).all()


def test_controle_nunca_tratado_na_janela(painel):
    c = cfg()
    g = pd.Timestamp("2021-04-01")
    ft = painel.groupby("unit_id")["first_treat"].first()
    fim = g + pd.DateOffset(months=c["depois"] * 3)
    cand = matching.candidatos_controle(painel, g, c["depois"], 3)
    assert all(pd.isna(ft[u]) or ft[u] > fim for u in cand)
    par = matching.parear_coorte(painel, g, c)
    assert set(par["pesos_controle"]) <= set(cand)
    assert not set(par["pesos_controle"]) & set(ft[ft.notna()].index)  # nenhum tratado vira controle aqui


def test_smd_depois_abaixo_de_0_1(painel):
    c = cfg()
    coortes = sorted(painel.groupby("unit_id")["first_treat"].first().dropna().unique())
    pares = [matching.parear_coorte(painel, pd.Timestamp(g), c) for g in coortes]
    tab = matching.balanceamento(pares, COVS)
    assert (tab["smd_antes"].abs() > 0.3).all()  # havia seleção
    assert (tab["smd_depois"].abs() < 0.1).all()
    gate = matching.validate_balance(tab, pares, c)
    assert gate["ok"], gate["falhas"]


def test_gate_falha_quando_caliper_descarta_mais_de_20(painel):
    c = cfg(caliper=1e-6)
    coortes = sorted(painel.groupby("unit_id")["first_treat"].first().dropna().unique())
    pares = [matching.parear_coorte(painel, pd.Timestamp(g), c) for g in coortes]
    gate = matching.validate_balance(matching.balanceamento(pares, COVS), pares, c)
    assert not gate["ok"]
    assert any(f["checagem"] == "descartados" for f in gate["falhas"])


def test_estimacao_empilhada_recupera_efeito(painel, tmp_path):
    ficha = {**FICHA_V2, "covariaveis": {**FICHA_V2["covariaveis"], "lista": {c: "" for c in COVS}}}
    r = matching.psm(painel, ficha)
    e = r["estimativa"]
    assert e["ic_inf"] <= -0.2 <= e["ic_sup"]
    assert set(r["painel_pareado"]["coorte_pareamento"]) == {"2021-04", "2022-04"}
    assert e["pre_teste"]["q"] == 7
    assert matching.grafico_balanceamento(r["balanceamento"], tmp_path / "b.png").exists()
