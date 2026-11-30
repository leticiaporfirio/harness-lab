"""estimate: recupera efeito plantado em painel sintético e aplica a regra de nível."""

import numpy as np
import pandas as pd
import pytest

from tools.estimate import capitais_no_painel, estimar, grafico_event_study, nivel_conclusao


def painel_sintetico(efeito=-0.3, tendencia_pre=0.0, n=90, seed=1):
    rng = np.random.default_rng(seed)
    periodos = pd.date_range("2019-01-01", "2023-12-01", freq="MS")
    coortes = [pd.Timestamp("2021-03-01"), pd.Timestamp("2021-09-01"), pd.Timestamp("2022-06-01"), pd.NaT]
    linhas = []
    for i in range(n):
        g = coortes[i % 4]
        a = rng.normal(10, 1)
        for k, per in enumerate(periodos):
            rel = None if pd.isna(g) else (per.year - g.year) * 12 + per.month - g.month
            y = a + 0.01 * k + rng.normal(0, 0.05)
            if rel is not None and rel >= 0:
                y += efeito
            if rel is not None and rel < 0 and tendencia_pre:
                y += -tendencia_pre * rel
            linhas.append((f"U{i:03d}", per, 1, g, y))
    p = pd.DataFrame(linhas, columns=["unit_id", "period", "eligible", "first_treat", "y_log_credito"])
    p["treated"] = (p["first_treat"].notna() & (p["period"] >= p["first_treat"])).astype(int)
    return p


@pytest.fixture(scope="module")
def res():
    return estimar(painel_sintetico(), "y_log_credito", antes=12, depois=12)


def test_recupera_efeito(res):
    assert res["ic_inf"] <= -0.3 <= res["ic_sup"]
    assert res["efeito"] == pytest.approx(-0.3, abs=0.03)
    assert res["n_tratados"] == 68 and res["n_coortes"] == 3
    assert res["pre_teste"]["q"] == 11
    assert res["pre_teste"]["p_valor"] > 0.05
    es = res["event_study"]
    assert es["rel_time"].min() == -12 and es["rel_time"].max() == 12


def test_detecta_pre_tendencia():
    r = estimar(painel_sintetico(tendencia_pre=0.02), "y_log_credito", antes=12, depois=12)
    assert r["pre_teste"]["p_valor"] < 0.05


def test_grafico(res, tmp_path):
    caminho = grafico_event_study(res["event_study"], tmp_path / "es.png", "teste", "associacao")
    assert caminho.exists() and caminho.stat().st_size > 1000


def test_nivel_conclusao():
    assert nivel_conclusao(False, True, True, 0.5, -0.1, [-0.1])[0] == "inconclusivo"
    assert nivel_conclusao(True, False, True, 0.5, -0.1, [-0.1])[0] == "inconclusivo"
    assert nivel_conclusao(True, True, False, 0.5, -0.1, [-0.1])[0] == "inconclusivo"
    assert nivel_conclusao(True, True, True, 0.01, -0.1, [-0.1])[0] == "associacao"
    assert nivel_conclusao(True, True, True, 0.5, -0.1, [-0.1, 0.02])[0] == "associacao"
    assert nivel_conclusao(True, True, True, 0.5, -0.1, [-0.1, -0.2])[0] == "causal_candidata"


def test_capitais():
    p = pd.DataFrame({"unit_id": ["1", "2"], "UF": ["PE", "PE"], "MUNICIPIO": ["RECIFE", "OLINDA"]})
    assert capitais_no_painel(p) == {"1"}
