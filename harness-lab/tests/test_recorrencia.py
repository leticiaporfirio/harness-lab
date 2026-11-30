"""Recorrência: decisão de rodar, revisão de dados, histórico e carta de controle."""

import json

import pandas as pd

from workflows import recorrencia as rc


def lista(refs=("202605", "202606", "202607"), tamanhos=None):
    tamanhos = tamanhos or [100] * len(refs)
    return pd.DataFrame({"ref": list(refs), "url": [f"/x/{r}_ESTBAN_AG.csv.zip" for r in refs],
                         "Tamanho": tamanhos, "DataPublicacao": ["2026-11-01T00:00:00Z"] * len(refs)})


def estado_de(lst, ultimo="2026-07", h="h1"):
    return {"ultimo_mes_dados": ultimo, "hash_dados": h,
            "arquivos": rc.metadados_arquivos(lst, "2026-05", ultimo.replace("-", ""))}


def test_decidir():
    lst = lista()
    assert rc.decidir(lst, None, "2026-05")["motivo"] == "primeira_execucao"
    est = estado_de(lst)
    assert rc.decidir(lst, est, "2026-05")["acao"] == "sem_dado_novo"
    novo = lista(("202605", "202606", "202607", "202608"))
    d = rc.decidir(novo, est, "2026-05")
    assert (d["acao"], d["motivo"], d["ultimo_publicado"]) == ("rodar", "novo_dado", "2026-08")
    revisada = lista(tamanhos=[100, 222, 100])
    d = rc.decidir(revisada, est, "2026-05")
    assert (d["acao"], d["motivo"], d["refs_alterados"]) == ("rodar", "verificar_revisao", ["202606"])


def test_motivo_final():
    d = {"motivo": "verificar_revisao"}
    assert rc.motivo_final(d, {"hash_dados": "a"}, "b") == "dado_revisado"
    assert rc.motivo_final(d, {"hash_dados": "a"}, "a") == "republicado_sem_mudanca"
    assert rc.motivo_final({"motivo": "novo_dado"}, None, "x") == "novo_dado"


def test_invalidar_cache(tmp_path):
    (tmp_path / "agencia").mkdir()
    alvo = tmp_path / "agencia" / "202606_ESTBAN_AG.csv.zip"
    alvo.write_bytes(b"x")
    assert rc.invalidar_cache(["202606"], lista(), tmp_path) == [alvo]
    assert not alvo.exists()


def _h(nivel, efeito, lo=None, hi=None, status="ok", ficha="v1"):
    return {"ficha_versao": ficha, "nivel": nivel, "efeito": str(efeito),
            "ic_inf": str(lo if lo is not None else efeito - 0.05),
            "ic_sup": str(hi if hi is not None else efeito + 0.05), "status_carta": status}


def test_carta_de_controle():
    nova = {"ficha_versao": "v1", "nivel": "associacao", "efeito": -0.1}
    assert rc.status_carta([], nova, True)[0] == "atencao"  # sem baseline
    assert rc.status_carta([], nova | {"nivel": "causal_candidata"}, True)[0] == "ok"  # vira baseline
    assert rc.status_carta([], nova, False)[0] == "dado"
    assert rc.status_carta([], nova | {"motivo": "dado_revisado"}, True)[0] == "dado"
    base = [_h("causal_candidata", -0.10, -0.15, -0.05)]
    dentro = {"ficha_versao": "v1", "nivel": "causal_candidata", "efeito": -0.12}
    fora = dentro | {"efeito": -0.30}
    assert rc.status_carta(base, dentro, True)[0] == "ok"
    assert rc.status_carta(base, fora, True)[0] == "atencao"
    assert rc.status_carta(base + [_h("causal_candidata", -0.30, status="atencao")], fora, True)[0] == "alerta"
    # uma execução 'dado' no meio não quebra a sequência nem conta como mudança
    assert rc.status_carta(base + [_h("causal_candidata", -0.30, status="atencao"),
                                   _h("inconclusivo", -0.9, status="dado")], fora, True)[0] == "alerta"
    assert rc.status_carta(base, dentro | {"nivel": "associacao"}, True)[0] == "alerta"  # nível caiu
    # baseline de outra ficha não vale (nova versão = nova baseline)
    assert rc.status_carta(base, fora | {"ficha_versao": "v2"}, True)[0] == "ok"


def test_historico_so_acrescenta_e_estado(tmp_path):
    hist, est = tmp_path / "h.csv", tmp_path / "estado.json"
    ctx = {"run_id": "r1", "ultimo_mes_dados": "2026-07", "hash_dados": "h", "lista": lista(),
           "params": {"inicio": "2026-05", "uf": "PE"}, "gate": {"ok": True},
           "versoes": {"ficha_versao": "v1", "pipeline_versao": "p@1.0.0", "contract_version": "1.0.0"},
           "resultado": {"nivel": "causal_candidata", "efeito": -0.1, "ic_inf": -0.15, "ic_sup": -0.05,
                         "n_tratados": 40, "n_coortes": 14}}
    l1 = rc.registrar_execucao(ctx, "abc", "primeira_execucao", hist, est)
    primeira = hist.read_text(encoding="utf-8")
    ctx2 = ctx | {"run_id": "r2", "resultado": ctx["resultado"] | {"efeito": -0.5}}
    l2 = rc.registrar_execucao(ctx2, "abc", "novo_dado", hist, est)
    assert hist.read_text(encoding="utf-8").startswith(primeira)  # linhas antigas intactas
    linhas = rc.ler_historico(hist)
    assert [x["run_id"] for x in linhas] == ["r1", "r2"]
    assert list(linhas[0].keys()) == rc.CAMPOS_HISTORICO
    assert (l1["status_carta"], l2["status_carta"]) == ("ok", "atencao")
    e = json.loads(est.read_text(encoding="utf-8"))
    assert e["run_id"] == "r2" and set(e["arquivos"]) == {"202605", "202606", "202607"}


def test_recorrente_sem_dado_novo(fonte_falsa, tmp_path, monkeypatch):
    from workflows import runner

    monkeypatch.chdir(tmp_path)
    (tmp_path / "runs").mkdir()
    rc.salvar_estado(estado_de(fonte_falsa["lista"]) | {"run_id": "r0", "nivel": "associacao"},
                     tmp_path / "runs" / "estado.json")
    ficha = __import__("pathlib").Path(__file__).resolve().parents[1] / "docs/fichas/agencias_credito_v1.yaml"
    monkeypatch.setattr(rc, "ESTADO", tmp_path / "runs" / "estado.json")
    # a ficha começa em 2019-01; a fonte falsa só tem 2026-05..07, então ajusta o início
    from tools import causal_panel

    original = causal_panel.carregar_ficha

    def ficha_curta(caminho):
        f = original(caminho)
        f["dados"]["inicio"] = "2026-05"
        return f

    monkeypatch.setattr(causal_panel, "carregar_ficha", ficha_curta)
    acao, log = runner.rodar_recorrente("PE", str(ficha))
    assert acao == "sem_dado_novo"
    eventos = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert [e["evento"] for e in eventos] == ["run_inicio", "sem_dado_novo", "run_fim"]
    assert runner.resumo_estado() == "r0|2026-07|associacao"


def _resultado_ok(**kw):
    r = {"nivel": "causal_candidata", "efeito": -0.2, "ic_inf": -0.4, "ic_sup": -0.01,
         "validacao": {"ok": True, "taxa_A": 0.9, "taxa_B": 0.85, "taxa_minima": 0.8},
         "consistencia_dr_psm": {"avaliada": False, "consistente": None, "motivo": "PSM não balanceou: só o DR conta"},
         "psm": {"balanceou": False, "efeito": -0.1}}
    return r | kw


def test_avaliar_baseline():
    assert rc.avaliar_baseline(_resultado_ok())[0]
    assert not rc.avaliar_baseline(_resultado_ok(nivel="associacao"))[0]
    assert not rc.avaliar_baseline(_resultado_ok(validacao={"ok": False, "taxa_A": 0.5, "taxa_B": 0.9}))[0]
    incons = {"avaliada": True, "consistente": False, "motivo": "sinais opostos"}
    assert not rc.avaliar_baseline(_resultado_ok(consistencia_dr_psm=incons))[0]
    # PSM balanceou mas não passou na validação dos placebos
    assert not rc.avaliar_baseline(_resultado_ok(psm={"balanceou": True}))[0]


def test_gravar_baseline_congelada(tmp_path):
    ctx = {"run_id": "r1", "ultimo_mes_dados": "2026-08", "hash_dados": "h",
           "versoes": {"ficha_versao": "fv2", "pipeline_versao": "p@2.0.0", "contract_version": "2.0.0"},
           "resultado": _resultado_ok()}
    b = rc.gravar_baseline(ctx, tmp_path)
    assert b["criada"] and (tmp_path / "baseline_fv2.json").exists()
    b2 = rc.gravar_baseline(ctx | {"run_id": "r2"}, tmp_path)
    assert not b2["criada"] and b2["existente"]
    assert rc.carregar_baseline("fv2", tmp_path)["run_id"] == "r1"
    sem = rc.gravar_baseline(ctx | {"resultado": _resultado_ok(nivel="inconclusivo"),
                                    "versoes": {"ficha_versao": "fv3"}}, tmp_path)
    assert not sem["criada"] and not (tmp_path / "baseline_fv3.json").exists()
