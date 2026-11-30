"""relatorio_execucao: números vêm dos artefatos gravados."""

import json

from tools.relatorio_execucao import coletar, escrever, metricas_por_etapa


def test_metricas_por_etapa():
    ev = [{"evento": "etapa_fim", "etapa": "x", "status": "ok", "metricas": {"a": 1}}]
    assert metricas_por_etapa(ev)["x"]["metricas"] == {"a": 1}


def test_coletar_e_escrever(tmp_path):
    log = tmp_path / "log.jsonl"
    eventos = [
        {"evento": "run_inicio", "run_id": "r1", "git_commit": "abc", "parametros": {"uf": "PE"}},
        {"evento": "etapa_fim", "etapa": "definir_tratamento", "status": "ok", "resumo": "",
         "metricas": {"fechamentos": 252, "municipios_com_fechamento": 58}},
        {"evento": "run_fim", "status": "concluido", "duracao_ms": 1000,
         "versoes": {"ficha_versao": "v1"},
         "resultado": {"nivel": "associacao", "efeito": -0.5, "ic_inf": -0.9, "ic_sup": -0.1,
                       "motivos": ["m"], "mensagem": "msg"}},
    ]
    log.write_text("\n".join(json.dumps(e) for e in eventos), encoding="utf-8")
    d = coletar(log, None, tmp_path / "h.csv", tmp_path / "e.json", None)
    texto = escrever(d)
    assert "252 em 58" in texto
    assert "**Associação**" in texto
    assert d["triagem"]["n"] == 12
