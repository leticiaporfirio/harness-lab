"""triage_eval: taxa de acerto e lista de erros."""

from tools.triage_eval import avaliar, carregar


def test_avaliar():
    gab = {1: {"caminho": "outro_agente", "agente_lider": "historiador", "motivo": "contagem"},
           2: {"caminho": "estudo_causal", "agente_lider": "investigador", "motivo": "efeito"},
           3: {"caminho": "recusar", "agente_lider": "investigador", "motivo": "sem decisão"}}
    resp = {1: {"caminho": "outro_agente", "agente_lider": "historiador"},
            2: {"caminho": "reformular", "agente_lider": "investigador"}}
    r = avaliar(resp, gab)
    assert r["acertos"] == {"caminho": 1, "agente_lider": 2}
    assert r["sem_resposta"] == [3]
    assert {(e["id"], e["campo"]) for e in r["erros"]} == {(2, "caminho"), (3, "caminho"),
                                                          (3, "agente_lider")}
    assert next(e for e in r["erros"] if e["id"] == 2)["motivo_esperado"] == "efeito"


def test_carregar(tmp_path):
    p = tmp_path / "g.yaml"
    p.write_text("casos:\n  - id: 7\n    caminho: biblioteca\n", encoding="utf-8")
    assert carregar(p, "casos") == {7: {"id": 7, "caminho": "biblioteca"}}
