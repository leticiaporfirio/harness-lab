"""Etapas da Parte C de ponta a ponta com município-mês sintético (sem rede)."""

import numpy as np
import pandas as pd
import pytest

from tools.causal_panel import carregar_ficha
from tools.report import efeito_com_nivel
from workflows import etapas_investigador as ei

FICHA = "docs/fichas/agencias_credito_v1.yaml"


def municipio_mes_sintetico(n=40, seed=3):
    """n municípios, jan/2019 a dez/2023. Um terço perde uma agência em uma de 3 datas e tem
    o crédito reduzido em 10% a partir do mês do fechamento."""
    rng = np.random.default_rng(seed)
    periodos = pd.date_range("2019-01-01", "2023-12-01", freq="MS")
    datas = [pd.Timestamp("2021-03-01"), pd.Timestamp("2021-09-01"), pd.Timestamp("2022-06-01")]
    linhas, fech = [], []
    for i in range(n):
        cod = f"26{i:05d}"
        g = datas[i % 3] if i < n // 3 else None
        base = rng.normal(17, 1)
        for k, per in enumerate(periodos):
            y = base + 0.005 * k + rng.normal(0, 0.03) + (-0.1 if g is not None and per >= g else 0)
            n_ag = 3 - (1 if g is not None and per >= g else 0)
            linhas.append((per, cod, "PE", f"M{i}", n_ag, n_ag, float(np.expm1(y)),
                           float(np.expm1(y - 2)), float(np.expm1(y - 1)), 0.0, 0))
        if g is not None:
            fech.append((g, "1", f"{i}9", cod))
    mm = pd.DataFrame(linhas, columns=["periodo", "CODMUN_IBGE", "UF", "MUNICIPIO", "n_agencias",
                                       "n_instituicoes", "credito", "dep_vista", "poupanca",
                                       "dep_prazo", "qa_nao_reporte"])
    fe = pd.DataFrame(fech, columns=["periodo", "CNPJ", "AGENCIA", "CODMUN_IBGE"])
    return mm, fe


def _ctx(tmp_path):
    mm, fe = municipio_mes_sintetico()
    return {"params": {"ficha": FICHA}, "municipio_mes": mm, "fechamentos": fe,
            "run_id": "teste", "run_dir": tmp_path, "ultimo_mes_dados": "2023-12",
            "hash_dados": "h" * 64, "meses_vazios": []}


ORDEM = ["receber_pergunta", "definir_estimando", "base_causal", "gate_contrato", "descritiva",
         "validacao_semissintetica", "pre_tendencias", "estimacao", "robustez", "relatorio",
         "revisao_humana"]


@pytest.fixture(scope="module")
def execucao(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("run")
    ctx = _ctx(tmp)
    status = {nome: getattr(ei, nome)(ctx).status for nome in ORDEM}
    return ctx, status, tmp


def test_fluxo_completo(execucao):
    ctx, status, tmp = execucao
    assert status["receber_pergunta"] == "ok"
    assert status["gate_contrato"] == "ok"
    assert ctx["versoes"]["pipeline_versao"].startswith("impacto_agencias@")
    r = ctx["resultado"]
    assert r["nivel"] in {"causal_candidata", "associacao", "inconclusivo"}
    assert r["efeito"] == pytest.approx(-0.1, abs=0.05)
    assert (tmp / "relatorio.md").exists() and (tmp / "event_study.png").exists()
    texto = (tmp / "relatorio.md").read_text(encoding="utf-8")
    assert "Nível de conclusão" in texto and "revisar: true" in texto
    assert ctx["extras_fim"]["versoes"]["ficha_versao"] == "agencias_credito_v1"


def test_gate_reprovado_sai_inconclusivo(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    for nome in ["receber_pergunta", "definir_estimando", "base_causal"]:
        getattr(ei, nome)(ctx)
    ctx["painel"]["contract_version"] = "0.0.0"  # quebra o contrato
    assert ei.gate_contrato(ctx).status == "aviso"
    for nome in ["validacao_semissintetica", "pre_tendencias", "estimacao", "robustez"]:
        assert getattr(ei, nome)(ctx).status == "aviso"  # não para o pipeline
    ei.relatorio(ctx)
    assert ctx["resultado"]["nivel"] == "inconclusivo"
    assert any("gate" in m for m in ctx["resultado"]["motivos"])


def test_decisoes_revisar():
    assert len(ei.decisoes_revisar(carregar_ficha(FICHA))) == 14


def test_efeito_sempre_com_nivel():
    assert efeito_com_nivel(-0.1, -0.2, 0.0, "associacao").startswith("**Associação**")
    assert "Inconclusivo" in efeito_com_nivel(None, None, None, "inconclusivo")
