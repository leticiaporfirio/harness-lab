"""build_dashboard: troca os logs de demonstração pelo log real sem tocar no modelo."""

import json
from pathlib import Path

import pytest

from tools.build_dashboard import build_dashboard, extrair_versoes, ler_historico, ultimo_log

MODELO_MIN = """<html><head><title>Orquestrador de estudos — harness-lab</title></head><body>
<div id="app"></div>
<script>
const DEMO_LOGS = ["{\\"evento\\": \\"run_inicio\\", \\"modo\\": \\"demo-ok\\"}"];
DEMO_LOGS.forEach(t => console.log(t));
</script>
</body></html>
"""


def _log(tmp_path: Path) -> Path:
    run = tmp_path / "runs" / "20261129-120000-abcdef"
    run.mkdir(parents=True)
    eventos = [
        {"evento": "run_inicio", "run_id": "20261129-120000-abcdef", "git_commit": "abc1234",
         "usuario": "fulano_local",
         "versoes": {"pipeline_versao": "impacto_agencias@1.0.0"}},
        {"evento": "run_fim", "run_id": "20261129-120000-abcdef", "status": "concluido",
         "versoes": {"ultimo_mes_dados": "2026-08", "hash_dados": "f" * 64,
                     "ficha_versao": "agencias_credito_v1", "contract_version": "1.0.0"},
         "resultado": {"nivel": "associacao", "efeito": -0.1, "ic_inf": -0.2, "ic_sup": 0.0}},
    ]
    caminho = run / "log.jsonl"
    caminho.write_text("\n".join(json.dumps(e) for e in eventos) + "\n", encoding="utf-8")
    (run / "event_study.png").write_bytes(b"\x89PNG-falso")
    return caminho


def test_build_dashboard(tmp_path):
    modelo = tmp_path / "orquestrador.html"
    modelo.write_text(MODELO_MIN, encoding="utf-8")
    hist = tmp_path / "historico.csv"
    hist.write_text("run_id,efeito,status_carta\nr1,-0.1,ok\nr2,-0.12,atencao\n", encoding="utf-8")
    saida = build_dashboard(_log(tmp_path), modelo=modelo, saida=tmp_path / "painel.html",
                            historico=hist)
    html = saida.read_text(encoding="utf-8")
    assert modelo.read_text(encoding="utf-8") == MODELO_MIN  # modelo intacto
    assert "demo-ok" not in html
    assert "20261129-120000-abcdef" in html
    assert "agencias_credito_v1" in html and "impacto_agencias@1.0.0" in html
    assert "data:image/png;base64," in html
    assert '"atencao"' in html  # histórico embutido
    assert html.count('<div id="painelExtra">') == 1
    assert "fulano_local" not in html and "usuario" not in html  # campo pessoal removido


def test_modelo_sem_ancora(tmp_path):
    modelo = tmp_path / "m.html"
    modelo.write_text("<html><body></body></html>", encoding="utf-8")
    with pytest.raises(ValueError):
        build_dashboard(_log(tmp_path), modelo=modelo, saida=tmp_path / "p.html",
                        historico=tmp_path / "nao_existe.csv")


def test_versoes_e_historico_vazio(tmp_path):
    from tools.build_dashboard import ler_log

    v = extrair_versoes(ler_log(_log(tmp_path)))
    assert v["git_commit"] == "abc1234" and v["ultimo_mes_dados"] == "2026-08"
    assert ler_historico(tmp_path / "nao_existe.csv") == []
    assert ultimo_log(tmp_path / "runs").parent.name == "20261129-120000-abcdef"
