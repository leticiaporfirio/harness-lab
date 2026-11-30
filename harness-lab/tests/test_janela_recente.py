"""M5: efeito das coortes recentes."""

import numpy as np
import pandas as pd
import pytest

from tools import estimate


def painel_recente(n_recentes=10, seed=5):
    """Coorte antiga (2022-Q2, efeito -0,3) e coortes recentes (efeito 0) até 2026-Q3."""
    rng = np.random.default_rng(seed)
    periodos = pd.date_range("2019-01-01", "2026-07-01", freq="QS")
    recentes = [pd.Timestamp("2025-10-01"), pd.Timestamp("2026-01-01"), pd.Timestamp("2026-07-01")]
    linhas = []
    for i in range(80):
        if i < 15:
            g, ef = pd.Timestamp("2022-04-01"), -0.3
        elif i < 15 + n_recentes:
            g, ef = recentes[i % 3], 0.0
        else:
            g, ef = pd.NaT, 0.0
        a = rng.normal(10, 1)
        for k, per in enumerate(periodos):
            d = (not pd.isna(g)) and per >= g
            linhas.append((f"U{i:02d}", per, 1, g, a + 0.01 * k + rng.normal(0, 0.02) + (ef if d else 0)))
    p = pd.DataFrame(linhas, columns=["unit_id", "period", "eligible", "first_treat", "y_log_credito"])
    p["treated"] = (p["first_treat"].notna() & (p["period"] >= p["first_treat"])).astype(int)
    return p


def test_janela_recente_isola_coortes_novas():
    res = estimate.estimar(painel_recente(), "y_log_credito", 8, 8, passo=3)
    assert res["efeito"] < -0.1  # acumulado puxado pela coorte antiga
    r = estimate.efeito_janela_recente(res, "2026-08")
    assert not r["sem_poder"]
    q = estimate.indice_periodo(pd.Series(pd.to_datetime(["2025-10-01", "2026-01-01"])), 3).tolist()
    assert r["coortes"] == q  # 2026-Q3 tem só 1 trimestre pós e fica fora
    assert r["ic_inf"] <= 0.0 <= r["ic_sup"]
    assert r["efeito"] == pytest.approx(0.0, abs=0.05)


def test_janela_recente_sem_poder():
    res = estimate.estimar(painel_recente(n_recentes=3), "y_log_credito", 8, 8, passo=3)
    r = estimate.efeito_janela_recente(res, "2026-08")
    assert r["sem_poder"] and r["efeito"] is None and r["n_municipios"] < 5
