"""simulate: base placebo e efeito plantado (sem rede, painel pequeno)."""

import numpy as np
import pandas as pd

from tools.simulate import base_placebo, plantar


def painel_fake(n=20, seed=0):
    rng = np.random.default_rng(seed)
    periodos = pd.date_range("2019-01-01", "2022-12-01", freq="MS")
    linhas = []
    for i in range(n):
        ft = pd.Timestamp("2021-06-01") if i < 5 else pd.NaT  # 5 tratados reais
        antes = 1 if i == 5 else 0  # unidade 5 teve fechamento antes: não entra no placebo
        for per in periodos:
            cred = float(np.exp(10 + rng.normal(0, 0.01)))
            linhas.append((f"U{i:02d}", per, 1, ft, antes, 0, cred))
    p = pd.DataFrame(linhas, columns=["unit_id", "period", "eligible", "first_treat",
                                      "qa_fechamento_antes_tratamento", "qa_zero_construcao", "credito"])
    p["treated"] = (p["first_treat"].notna() & (p["period"] >= p["first_treat"])).astype(int)
    p["y_log_credito"] = np.log1p(p["credito"])
    return p


def test_base_placebo_so_unidades_limpas_e_seed():
    p = painel_fake()
    b1 = base_placebo(p, 0.5, seed=7)
    b2 = base_placebo(p, 0.5, seed=7)
    pd.testing.assert_frame_equal(b1, b2)  # seed fixa → mesmo sorteio
    assert set(b1["unit_id"]) == {f"U{i:02d}" for i in range(6, 20)}
    tratados = b1.groupby("unit_id")["first_treat"].first().dropna()
    assert len(tratados) == 7
    assert set(tratados) == {pd.Timestamp("2021-06-01")}  # datas vêm das datas reais
    assert (b1.loc[b1["first_treat"].isna(), "rel_time"].isna()).all()


def test_plantar_efeito_e_tendencia():
    b = base_placebo(painel_fake(), 0.5, seed=7)
    a = plantar(b, -0.05)
    d = a["y_log_credito"] - b["y_log_credito"]
    assert np.allclose(d[b["treated"] == 1], -0.05, atol=1e-3)
    assert np.allclose(d[b["treated"] == 0], 0.0)
    bb = plantar(b, -0.05, tendencia_pre=0.01)
    pre = b["rel_time"].astype(float) == -10
    assert np.allclose((bb["y_log_credito"] - b["y_log_credito"])[pre], 0.10, atol=1e-3)


def test_sensibilidade_seeds_conta(monkeypatch):
    from tools import simulate

    def falsa(painel, ficha, seed):
        a = {"passou": seed % 2 == 0, "nivel": "causal_candidata", "efeito": -0.05,
             "ic_inf": -0.1, "ic_sup": 0.01, "p_pre": 0.01 if seed == 3 else 0.5}
        b = {"passou": True, "p_pre": 0.001}
        return {"ok": a["passou"] and b["passou"], "A": a, "B": b}

    monkeypatch.setattr(simulate, "validacao_semissintetica", falsa)
    ficha = {"decisoes": {"criterio_de_parada": {"alpha": 0.05}}}
    r = simulate.sensibilidade_seeds(None, ficha, [1, 2, 3, 4])
    assert (r["n"], r["aprovadas"], r["A_passou"], r["B_passou"]) == (4, 2, 2, 4)
    assert r["A_rejeita_pre"] == 1 and r["A_ic_contem_zero"] == 4
