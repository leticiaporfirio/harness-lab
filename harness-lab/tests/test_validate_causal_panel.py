"""Gate de contrato: cada regra com base boa e base quebrada."""

import copy

import pandas as pd
import pytest

from tests.test_causal_panel import FECH, FICHA, mm_fake
from tools import validate_causal_panel as v
from tools.causal_panel import build_causal_panel


@pytest.fixture
def boa():
    return build_causal_panel(mm_fake(), FECH, FICHA)


def test_base_boa_passa_tudo(boa):
    res = v.validar(boa, FICHA)
    assert res["ok"], res["falhas"]
    assert len(res["regras"]) == 7


def test_chave_unica(boa):
    assert v.regra_chave_unica(boa)["ok"]
    assert not v.regra_chave_unica(pd.concat([boa, boa.iloc[[0]]]))["ok"]


def test_tratamento_absorvente(boa):
    assert v.regra_tratamento_absorvente(boa)["ok"]
    q = boa.copy()
    idx = q[(q["unit_id"] == "A") & (q["period"] == "2021-05-01")].index
    q.loc[idx, "treated"] = 0
    assert not v.regra_tratamento_absorvente(q)["ok"]


def test_covariavel_pre(boa):
    assert v.regra_covariavel_pre(boa, FICHA)["ok"]
    q = boa.copy()
    q["qa_x_ultimo_mes"] = pd.Timestamp("2021-03-01")
    assert not v.regra_covariavel_pre(q, FICHA)["ok"]
    q = boa.copy()
    q.loc[q.index[0], "x_porte"] = 999.0  # varia no tempo
    assert not v.regra_covariavel_pre(q, FICHA)["ok"]


def test_comparacao_por_coorte(boa):
    assert v.regra_comparacao_por_coorte(boa)["ok"]
    q = boa.copy()
    # C passa a ser tratado na mesma coorte de B: a coorte mais tardia fica sem comparação
    q.loc[q["unit_id"] == "C", "first_treat"] = pd.Timestamp("2021-04-01")
    assert not v.regra_comparacao_por_coorte(q)["ok"]


def test_periodo_pre_minimo(boa):
    assert v.regra_periodo_pre_minimo(boa, FICHA)["ok"]
    q = boa[boa["period"] >= "2020-10-01"]  # A e B ficam com menos de 12 meses pré
    assert not v.regra_periodo_pre_minimo(q, FICHA)["ok"]


def test_zero_construcao(boa):
    assert v.regra_zero_construcao(boa, FICHA)["ok"]
    sem_regra = copy.deepcopy(FICHA)
    sem_regra["decisoes"].pop("zero_por_construcao")
    assert not v.regra_zero_construcao(boa, sem_regra)["ok"]


def test_versao_contrato(boa):
    assert v.regra_versao_contrato(boa, "1.0.0")["ok"]
    assert not v.regra_versao_contrato(boa, "2.0.0")["ok"]  # diferente da ficha
    assert not v.regra_versao_contrato(boa.drop(columns="contract_version"), "1.0.0")["ok"]
    q = boa.copy()
    q["contract_version"] = "0.9.0"
    assert not v.regra_versao_contrato(q, "0.9.0")["ok"]  # não suportada pelo contrato


def test_gate_v2():
    from tests.test_causal_panel import FICHA_V2

    p = build_causal_panel(mm_fake(), FECH, FICHA_V2)
    res = v.validar(p, FICHA_V2)
    assert res["ok"], res["falhas"]
    q = p.copy()
    q["qa_x_ultimo_mes"] = q["period"] + pd.DateOffset(months=3)  # usa mês do período seguinte
    assert not v.regra_covariavel_pre(q, FICHA_V2)["ok"]
