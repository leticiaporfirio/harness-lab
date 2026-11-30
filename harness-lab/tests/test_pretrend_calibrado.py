"""M2: teste de pré-tendências calibrado por placebo."""

import numpy as np
import pandas as pd

from tools import estimate
from tools.causal_panel import carregar_ficha

FICHA_V2 = carregar_ficha("docs/fichas/agencias_credito_v2.yaml")


def painel_sim(rng, n=40, tendencia_pre=0.0, n_trat=12):
    """Painel trimestral; tratados sorteados ao acaso (permutáveis com os placebos sob H0)."""
    periodos = pd.date_range("2019-01-01", "2024-10-01", freq="QS")
    coortes = [pd.Timestamp("2021-04-01"), pd.Timestamp("2022-01-01"), pd.Timestamp("2022-10-01")]
    trat = set(rng.choice(n, size=n_trat, replace=False))
    linhas = []
    for i in range(n):
        g = coortes[i % 3] if i in trat else pd.NaT
        a = rng.normal(10, 1)
        for k, per in enumerate(periodos):
            rel = None if pd.isna(g) else (per.year - g.year) * 12 + per.month - g.month
            y = a + 0.01 * k + rng.normal(0, 0.05)
            if rel is not None and rel < 0:
                y += -tendencia_pre * rel / 3
            linhas.append((f"U{i:02d}", per, 1, g, y))
    p = pd.DataFrame(linhas, columns=["unit_id", "period", "eligible", "first_treat", "y_log_credito"])
    p["treated"] = (p["first_treat"].notna() & (p["period"] >= p["first_treat"])).astype(int)
    return p


def estimador_rapido(painel, resultado, ficha):
    """Estatística barata (diferença de inclinação pré entre tratados e nunca tratados ao
    quadrado), só para medir o tamanho da maquinaria de placebo em muitas repetições."""
    el = painel[painel["eligible"] == 1]
    t = estimate.indice_periodo(el["period"], 3)
    pre = el[(el["first_treat"].isna()) | (el["period"] < el["first_treat"])].assign(t=t)
    incl = pre.groupby("unit_id").apply(lambda g: np.polyfit(g["t"], g[resultado], 1)[0], include_groups=False)
    tratado = el.groupby("unit_id")["first_treat"].first().notna()
    d = incl[tratado].mean() - incl[~tratado].mean()
    return {"pre_teste": {"F": float(d * d), "W": None, "p_valor": None}}


def test_p_calibrado_e_holdout():
    assert estimate.p_calibrado(2.0, [1.0, 2.0, 3.0, 0.5]) == 0.5
    assert estimate.p_calibrado(None, [1.0]) is None
    assert estimate.calibracao_holdout(list(range(10))) is None
    assert 0.0 <= estimate.calibracao_holdout(list(np.random.default_rng(0).normal(size=200))) <= 0.15


def test_painel_placebo_preserva_coortes():
    p = painel_sim(np.random.default_rng(0))
    pl = estimate.painel_placebo(p, np.random.default_rng(1))
    reais = p.groupby("unit_id")["first_treat"].first()
    fakes = pl.groupby("unit_id")["first_treat"].first()
    assert set(pl["unit_id"]) == set(reais[reais.isna()].index)  # só não tratados
    assert fakes.dropna().value_counts().sort_index().tolist() == reais.dropna().value_counts().sort_index().tolist()


def test_tamanho_do_teste_sem_pre_tendencia():
    """Sem pré-tendência, a taxa de rejeição a 5% fica entre 2% e 10%."""
    rng = np.random.default_rng(2026)
    rejeicoes, reps = 0, 120
    for r in range(reps):
        p = painel_sim(rng)
        res = estimate.pretrend_test_calibrado(p, FICHA_V2, n_placebos=40, seed=r, estimador=estimador_rapido)
        rejeicoes += res["p_calibrado"] < 0.05
    assert 0.02 <= rejeicoes / reps <= 0.10


def test_poder_com_pre_tendencia():
    rng = np.random.default_rng(7)
    rej = [estimate.pretrend_test_calibrado(painel_sim(rng, tendencia_pre=0.03), FICHA_V2, n_placebos=40,
                                            seed=r, estimador=estimador_rapido)["p_calibrado"] < 0.05
           for r in range(20)]
    assert np.mean(rej) > 0.8


def test_calibrado_com_estimador_da_ficha():
    """Integração com o Callaway & Sant'Anna da ficha v2 (sem covariáveis no painel simulado)."""
    ficha = {**FICHA_V2, "decisoes": {**FICHA_V2["decisoes"],
                                      "estimando": {**FICHA_V2["decisoes"]["estimando"],
                                                    "covariaveis_na_estimacao": [], "est_method": "reg"}}}
    com = estimate.pretrend_test_calibrado(painel_sim(np.random.default_rng(3), tendencia_pre=0.05),
                                           ficha, n_placebos=20, seed=1)
    assert com["p_calibrado"] < 0.05 and com["falhas"] == 0
    sem = estimate.pretrend_test_calibrado(painel_sim(np.random.default_rng(4)), ficha, n_placebos=20, seed=1)
    assert sem["p_calibrado"] > 0.05
