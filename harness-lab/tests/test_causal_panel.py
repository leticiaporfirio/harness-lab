"""build_causal_panel: tratamento absorvente, rel_time, zero por construção e covariáveis pré."""

import numpy as np
import pandas as pd
import pytest

from tools.causal_panel import build_causal_panel, carregar_ficha, resumo_painel, versoes_suportadas

FICHA = carregar_ficha("docs/fichas/agencias_credito_v1.yaml")


def mm_fake(periodos=None):
    """3 municípios, jan/2019 a jun/2021, sem 2020-06 (mês sem arquivo).

    A: tem agência o tempo todo; fecha 1 agência em 2021-03 e outra em 2021-05.
    B: perde a última agência em 2021-04 (some do DP); fechamento em 2020-02 também.
    C: nunca fecha. D: só aparece em 2019-06 (não elegível).
    """
    periodos = periodos or [p for p in pd.date_range("2019-01-01", "2021-06-01", freq="MS")
                            if p != pd.Timestamp("2020-06-01")]
    linhas = []
    for i, per in enumerate(periodos):
        linhas.append(("A", per, 3 if per < pd.Timestamp("2021-03-01") else 2, 100.0 + i))
        if per < pd.Timestamp("2021-04-01"):
            linhas.append(("B", per, 1, 50.0))
        m = (per.year - 2019) * 12 + per.month - 1  # mês de calendário
        linhas.append(("C", per, 2, np.exp(m * 0.01) * 80))
        if per >= pd.Timestamp("2019-06-01"):
            linhas.append(("D", per, 1, 10.0))
    df = pd.DataFrame(linhas, columns=["CODMUN_IBGE", "periodo", "n_agencias", "credito"])
    df["n_instituicoes"] = df["n_agencias"]
    df["dep_vista"] = df["credito"] / 10
    df["poupanca"] = df["credito"] / 5
    df["dep_prazo"] = 0.0
    df["UF"] = "PE"
    df["MUNICIPIO"] = df["CODMUN_IBGE"]
    df["qa_nao_reporte"] = 0
    return df


FECH = pd.DataFrame({"periodo": pd.to_datetime(["2020-02-01", "2021-03-01", "2021-04-01", "2021-05-01"]),
                     "CODMUN_IBGE": ["B", "A", "B", "A"], "CNPJ": "1", "AGENCIA": ["1", "2", "3", "4"]})


@pytest.fixture
def painel():
    return build_causal_panel(mm_fake(), FECH, FICHA)


def test_nucleo_e_chave(painel):
    for c in ["unit_id", "period", "eligible", "first_treat", "treated", "rel_time",
              "y_log_credito", "y_log_dep_vista", "y_log_poupanca", "x_porte",
              "x_tendencia_credito", "x_n_instituicoes", "contract_version"]:
        assert c in painel.columns
    assert not painel.duplicated(["unit_id", "period"]).any()
    assert painel["period"].nunique() == 29  # mês sem arquivo não é criado
    assert (painel["contract_version"] == FICHA["contract_version"]).all()
    assert FICHA["contract_version"] in versoes_suportadas()


def test_tratamento_absorvente_primeiro_fechamento(painel):
    a = painel[painel["unit_id"] == "A"].set_index("period")
    assert a["first_treat"].iloc[0] == pd.Timestamp("2021-03-01")  # só o primeiro
    assert a.loc["2021-02-01", "treated"] == 0
    assert (a.loc["2021-03-01":, "treated"] == 1).all()
    assert a.loc["2021-03-01", "rel_time"] == 0
    assert a.loc["2020-07-01", "rel_time"] == -8  # meses de calendário, apesar do mês faltante
    c = painel[painel["unit_id"] == "C"]
    assert c["first_treat"].isna().all() and c["rel_time"].isna().all() and (c["treated"] == 0).all()


def test_zero_por_construcao_e_elegibilidade(painel):
    b = painel[painel["unit_id"] == "B"].set_index("period")
    assert b.loc["2021-05-01", "qa_zero_construcao"] == 1
    assert b.loc["2021-05-01", "y_log_credito"] == 0.0
    assert b["first_treat"].iloc[0] == pd.Timestamp("2021-04-01")  # fechamento de 2020 ignorado
    assert b["qa_fechamento_antes_tratamento"].iloc[0] == 1
    el = painel.groupby("unit_id")["eligible"].first()
    assert el.to_dict() == {"A": 1, "B": 1, "C": 1, "D": 0}
    d = painel[painel["unit_id"] == "D"].set_index("period")
    assert d.loc["2019-01-01", "qa_zero_construcao"] == 1
    assert d["qa_lacuna_interna"].sum() == 0


def test_covariaveis_so_pre(painel):
    c = painel[painel["unit_id"] == "C"]
    assert c["x_tendencia_credito"].nunique() == 1
    assert c["x_tendencia_credito"].iloc[0] == pytest.approx(0.01, rel=0.05)
    assert (painel["qa_x_ultimo_mes"] == pd.Timestamp("2020-12-01")).all()
    # mudar o crédito depois de 2020 não muda as covariáveis
    mm2 = mm_fake()
    mm2.loc[mm2["periodo"] >= "2021-01-01", "credito"] *= 10
    p2 = build_causal_panel(mm2, FECH, FICHA)
    pd.testing.assert_series_equal(painel["x_porte"], p2["x_porte"])


def test_resumo(painel):
    r = resumo_painel(painel)
    assert r["elegiveis"] == 3 and r["tratados"] == 2 and r["coortes"] == 2
    assert r["municipios_sem_agencia_no_fim"] == 1
    assert r["tratados_que_ficaram_sem_agencia"] == 1


FICHA_V2 = carregar_ficha("docs/fichas/agencias_credito_v2.yaml")


@pytest.fixture
def painel_v2():
    return build_causal_panel(mm_fake(), FECH, FICHA_V2)


def test_v2_trimestral_e_exclusao(painel_v2):
    p = painel_v2
    assert set(p["period"].dt.month) <= {1, 4, 7, 10}
    assert not p.duplicated(["unit_id", "period"]).any()
    el = p.groupby("unit_id")["eligible"].first().to_dict()
    assert el["B"] == 0  # perdeu a última agência: fora da análise principal
    assert el["A"] == 1 and el["C"] == 1
    assert p.loc[p["unit_id"] == "B", "qa_excluido_sem_agencia"].max() == 1
    a = p[p["unit_id"] == "A"].set_index("period")
    assert a["first_treat"].iloc[0] == pd.Timestamp("2021-01-01")  # mar/2021 → 1º trimestre
    assert a.loc["2021-01-01", "rel_time"] == 0 and a.loc["2020-10-01", "rel_time"] == -3
    assert (p["contract_version"] == "2.0.0").all()


def test_v2_covariaveis_moveis_sem_futuro():
    base = build_causal_panel(mm_fake(), FECH, FICHA_V2)
    mm2 = mm_fake()
    mm2.loc[mm2["periodo"] >= "2021-01-01", "credito"] *= 10  # muda só o futuro de 2020-Q4
    alt = build_causal_panel(mm2, FECH, FICHA_V2)
    q4 = (base["period"] == "2020-10-01")
    cols = ["x_log_credito_pre", "x_tend_credito_pre", "x_razao_cred_dep_pre"]
    pd.testing.assert_frame_equal(base.loc[q4, cols].reset_index(drop=True),
                                  alt.loc[q4, cols].reset_index(drop=True))
    assert (pd.to_datetime(base["qa_x_ultimo_mes"]) < base["period"] + pd.DateOffset(months=3)).all()
    c = base[(base["unit_id"] == "C") & (base["period"] == "2020-10-01")]
    assert c["x_tend_credito_pre"].iloc[0] == pytest.approx(0.01, rel=0.05)
