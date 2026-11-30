"""Etapas reais da Parte A (Historiador) com fonte falsa, sem rede."""

import pandas as pd

from tools.estban import hash_arquivos
from workflows import etapas_agencias as ea


def _ctx(uf="PE", inicio="2026-05", fim="ultimo"):
    return {"params": {"inicio": inicio, "fim": fim, "uf": uf}}


def test_resolver_fim():
    lista = pd.DataFrame({"ref": ["202401", "202608", "202512"]})
    assert ea.resolver_fim("ultimo", lista) == "2026-08"
    assert ea.resolver_fim("2025-01", lista) == "2025-01"


def test_hash_arquivos_muda_com_conteudo(tmp_path):
    a, b = tmp_path / "202601.zip", tmp_path / "202602.zip"
    a.write_bytes(b"x")
    b.write_bytes(b"y")
    h1 = hash_arquivos([a, b])
    assert h1 == hash_arquivos([b, a])  # ordem não importa
    b.write_bytes(b"y-revisado")
    assert hash_arquivos([a, b]) != h1


def test_pipeline_historiador(fonte_falsa):
    ctx = _ctx()
    r = ea.baixar_dados(ctx)
    assert r.status == "aviso"  # há mês vazio
    assert r.metricas["meses_baixados"] == 3
    assert r.metricas["meses_vazios"] == 1
    assert ctx["meses_vazios"] == ["2026-06"]
    assert ctx["ultimo_mes_dados"] == "2026-07"
    assert set(ctx["agencia_bruta"]["UF"]) == {"PE"}
    assert len(ctx["hash_dados"]) == 64

    r = ea.qualidade_dados(ctx)
    assert r.status == "aviso"
    assert r.metricas["instituicao_mes_sem_reporte"] == 1

    r = ea.construir_dp(ctx)
    assert r.metricas["municipios"] == 2
    assert r.metricas["meses"] == 2

    r = ea.definir_tratamento(ctx)
    assert r.metricas["fechamentos"] == 1  # agência 2 some; banco Z só não reportou
    assert r.metricas["municipios_com_fechamento"] == 1
    assert ctx["fechamentos"]["AGENCIA"].tolist() == ["2"]
