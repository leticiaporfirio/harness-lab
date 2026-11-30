"""Etapas reais da triagem (Parte B) e do Investigador (Parte C).

Mesmo contrato das etapas do Historiador: recebem `ctx`, gravam nele o que produzem e devolvem
um `ResultadoEtapa` com contagens, métricas e decisões (nunca dados linha a linha).
Gate ou validação semi-sintética reprovados não param o pipeline: o nível sai `inconclusivo`.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from tools import estimate, report
from tools.causal_panel import (
    build_causal_panel,
    carregar_ficha,
    resumo_painel,
)
from tools import matching
from tools.simulate import validacao_multissemente as _validacao_multissemente
from tools.simulate import validacao_semissintetica as _validacao_semissintetica
from tools.validate_causal_panel import validar
from workflows.tipos import Decisao, ResultadoEtapa

FICHA_PADRAO = Path("docs/fichas/agencias_credito_v2.yaml")  # ficha ativa (v2 desde 2026-11-30)
TRIAGEM = Path("evals/triage_respostas.yaml")
VERSION = Path("workflows/VERSION")


def pipeline_versao() -> str:
    """Versão do workflow (workflows/VERSION)."""
    return VERSION.read_text(encoding="utf-8").strip() if VERSION.exists() else "desconhecida"


def ficha_do_ctx(ctx: dict) -> dict:
    """Carrega (uma vez) a ficha indicada em ctx['params']['ficha'] ou a padrão."""
    if "ficha" not in ctx:
        ctx["ficha"] = carregar_ficha(ctx.get("params", {}).get("ficha") or FICHA_PADRAO)
    return ctx["ficha"]


def decisoes_revisar(ficha: dict) -> list[str]:
    """Decisões da ficha marcadas com revisar: true, em texto curto."""
    return [f"{nome}: {d.get('valor')}" for nome, d in ficha["decisoes"].items()
            if isinstance(d, dict) and d.get("revisar")]


def parametros_estimacao(ficha: dict) -> tuple[int, int, float]:
    """(períodos antes, períodos depois, alpha) da ficha."""
    c = estimate.config_estimacao(ficha)
    return c["antes"], c["depois"], c["alpha"]


def unidade_periodo(ficha: dict) -> str:
    return "trimestres" if estimate.config_estimacao(ficha)["passo"] == 3 else "meses"


CALIBRACAO_FAIXA = (0.02, 0.10)


def _gate_ok(ctx: dict) -> bool:
    return bool(ctx.get("gate", {}).get("ok", False))


def _nao_executada() -> ResultadoEtapa:
    return ResultadoEtapa("aviso", "Não executada: gate de contrato falhou.")


# ---------------------------------------------------------------------------
# Triagem e ficha
# ---------------------------------------------------------------------------

def receber_pergunta(ctx: dict) -> ResultadoEtapa:
    """Lê a saída da triagem para a pergunta da ficha."""
    ficha = ficha_do_ctx(ctx)
    ref = ficha.get("triagem", {})
    dados = yaml.safe_load(Path(ref.get("fonte", TRIAGEM)).read_text(encoding="utf-8"))
    item = next((r for r in dados["respostas"] if int(r["id"]) == int(ref.get("id", 5))), None)
    if item is None:
        return ResultadoEtapa("parar", "Pergunta da ficha não encontrada na triagem.")
    ctx["triagem"] = item
    ok = item["caminho"] == "estudo_causal" and item["agente_lider"] == "investigador"
    return ResultadoEtapa(
        "ok" if ok else "parar",
        f"Triagem: caminho {item['caminho']}, líder {item['agente_lider']}.",
        saidas={"caminho": item["caminho"], "agente_lider": item["agente_lider"],
                "agentes_apoio": item.get("agentes_apoio", [])},
        decisoes=[Decisao("fato", item["motivo"]),
                  Decisao("fato", "Mensagem ao solicitante: " + item["mensagem_ao_solicitante"])],
    )


def definir_estimando(ctx: dict) -> ResultadoEtapa:
    """Carrega a ficha congelada e lista as decisões que precisam de revisão humana."""
    ficha = ficha_do_ctx(ctx)
    if ficha.get("status") != "congelada":
        return ResultadoEtapa("parar", "Ficha não está congelada: não é possível estimar.")
    dec = ficha["decisoes"]
    ctx["versoes"] = {"ficha_versao": ficha["ficha_versao"], "pipeline_versao": pipeline_versao(),
                      "contract_version": str(ficha.get("contract_version"))}
    revisar = decisoes_revisar(ficha)
    return ResultadoEtapa(
        "aviso" if revisar else "ok",
        f"Ficha {ficha['ficha_versao']} congelada; {len(revisar)} decisões padrão a revisar.",
        saidas={"ficha_versao": ficha["ficha_versao"], "estimando": dec["estimando"]["valor"],
                "tratamento": dec["tratamento"]["valor"], "comparacao": dec["comparacao"]["valor"],
                "resultado": dec["resultado_principal"]["valor"], "janela": dec["janela"]["valor"]},
        metricas={"decisoes_revisar": len(revisar)},
        decisoes=[Decisao("pendente", "Revisar decisão padrão — " + r) for r in revisar],
    )


# ---------------------------------------------------------------------------
# Base, gate e descritiva
# ---------------------------------------------------------------------------

def base_causal(ctx: dict) -> ResultadoEtapa:
    """Monta a base causal (contrato causal_panel)."""
    painel = build_causal_panel(ctx["municipio_mes"], ctx["fechamentos"], ficha_do_ctx(ctx))
    ctx["painel"] = painel
    r = resumo_painel(painel)
    ctx["resumo_painel"] = r
    decisoes = [
        Decisao("fato", f"{r['tratados_que_ficaram_sem_agencia']} tratados ficaram sem nenhuma agência "
                "(saldo zero por construção mantido, regra da ficha)."),
        Decisao("fato", f"{r['municipios_sem_agencia_no_fim']} municípios elegíveis terminam o período "
                "sem agência."),
    ]
    if r["elegiveis_com_fechamento_antes_tratamento"]:
        decisoes.append(Decisao("hipotese", f"{r['elegiveis_com_fechamento_antes_tratamento']} elegíveis "
                                "tiveram fechamento antes de 2021 e entram como comparação."))
    return ResultadoEtapa("ok", f"Base causal: {r['elegiveis']} elegíveis, {r['tratados']} tratados, "
                          f"{r['coortes']} coortes.", saidas={"contract_version": str(ficha_do_ctx(ctx).get("contract_version"))},
                          metricas=r, decisoes=decisoes)


def gate_contrato(ctx: dict) -> ResultadoEtapa:
    """Gate de contrato."""
    res = validar(ctx["painel"], ficha_do_ctx(ctx))
    ctx["gate"] = res
    decisoes = [Decisao("fato", f"{r['regra']}: {r['detalhe']}") for r in res["regras"]]
    if not res["ok"]:
        decisoes.append(Decisao("fato", "Gate reprovado: resultado será inconclusivo."))
    return ResultadoEtapa(
        "ok" if res["ok"] else "aviso",
        "Gate de contrato aprovado." if res["ok"] else f"Gate reprovado em {len(res['falhas'])} regra(s).",
        metricas={r["regra"]: ("ok" if r["ok"] else "falhou") for r in res["regras"]},
        decisoes=decisoes)


def descritiva(ctx: dict) -> ResultadoEtapa:
    """Médias de 2019–2020 por grupo (tratados x nunca tratados)."""
    ficha = ficha_do_ctx(ctx)
    y = ficha["decisoes"]["resultado_principal"]["valor"]
    cov = ficha["covariaveis"]["periodo"]
    p = ctx["painel"]
    el = p[(p["eligible"] == 1) & (p["period"] >= cov["inicio"]) & (p["period"] <= cov["fim"])]
    grupo = el["first_treat"].notna().map({True: "tratados", False: "nunca_tratados"})
    medias = el.groupby(grupo)[[y, "n_agencias"]].mean()
    m = {f"{c}_{g}": round(float(medias.loc[g, c]), 4) for g in medias.index for c in medias.columns}
    dif = m.get(f"{y}_tratados", 0.0) - m.get(f"{y}_nunca_tratados", 0.0)
    return ResultadoEtapa(
        "ok", f"Em 2019–2020, {y} médio dos tratados menos o dos nunca tratados: {dif:.3f}.",
        metricas=m,
        decisoes=[Decisao("fato", "Tratados e nunca tratados diferem em nível antes do tratamento; "
                          "o DiD compara variações, não níveis.")])


# ---------------------------------------------------------------------------
# Validação, estimação e robustez
# ---------------------------------------------------------------------------

def grupo_comparavel(ctx: dict) -> ResultadoEtapa:
    """PSM por coorte e gate de balanceamento (ficha com `comparabilidade`)."""
    ficha = ficha_do_ctx(ctx)
    if "comparabilidade" not in ficha["decisoes"]:
        ctx["psm"] = None
        return ResultadoEtapa("ok", "Não se aplica: a ficha não pede grupo pareado.")
    if not _gate_ok(ctx):
        ctx["psm"] = None
        return _nao_executada()
    r = matching.psm(ctx["painel"], ficha)
    ctx["psm"] = r
    run_dir = Path(ctx["run_dir"])
    r["balanceamento"].to_csv(run_dir / "balanceamento.csv", index=False)
    matching.grafico_balanceamento(r["balanceamento"], run_dir / "balanceamento.png", r["cfg"]["smd_max"])
    g, e = r["gate"], r["estimativa"]
    met = {"balanceou": g["ok"], "smd_max_antes": round(g["smd_max_antes"], 3),
           "smd_max_depois": round(g["smd_max_depois"], 3), "tratados": g["n_tratados"],
           "tratados_pareados": g["n_pareados"], "descartados_pct": round(100 * g["descartados_frac"], 1),
           "tamanho_efetivo": round(g["ess"], 1)}
    if e:
        met |= {"psm_att": round(e["efeito"], 4), "psm_ic": [round(e["ic_inf"], 4), round(e["ic_sup"], 4)],
                "psm_p_pre_assintotico": round(e["pre_teste"]["p_valor"], 4) if e["pre_teste"]["p_valor"] is not None else None}
    decisoes = [Decisao("fato", c["detalhe"]) for c in g["checagens"]]
    decisoes.append(Decisao("fato", "Gate de balanceamento aprovado: o PSM entra na comparação com o DR."
                            if g["ok"] else "Gate de balanceamento reprovado: o PSM não entra no resultado; "
                            "só o estimador duplamente robusto conta."))
    return ResultadoEtapa("ok" if g["ok"] else "aviso",
                          "Pareamento balanceado." if g["ok"] else "Pareamento não balanceou.",
                          saidas={"balanceamento_csv": str(run_dir / "balanceamento.csv"),
                                  "balanceamento_png": str(run_dir / "balanceamento.png")},
                          metricas=met, decisoes=decisoes)


def calibrar_teste(ctx: dict) -> ResultadoEtapa:
    """Distribuição de referência do teste de pré-tendências por placebo (ficha v2)."""
    ficha = ficha_do_ctx(ctx)
    c = estimate.config_estimacao(ficha)
    if c["teste"] != "calibrado":
        ctx["referencia_placebo"] = None
        return ResultadoEtapa("ok", "Não se aplica: a ficha usa o teste assintótico.")
    if not _gate_ok(ctx):
        ctx["referencia_placebo"] = None
        return _nao_executada()
    ref = estimate.distribuicao_placebo(ctx["painel"], ficha, c["n_placebos"], c["seed"])
    hold = estimate.calibracao_holdout(ref["estatisticas"], c["alpha"])
    ok = hold is not None and CALIBRACAO_FAIXA[0] <= hold <= CALIBRACAO_FAIXA[1]
    ctx["referencia_placebo"] = ref
    ctx["calibracao"] = {"holdout": hold, "ok": ok, "n_placebos": c["n_placebos"],
                         "validos": len(ref["estatisticas"]), "falhas": ref["falhas"], "segundos": ref["segundos"]}
    psm = ctx.get("psm")
    if psm and psm["gate"]["ok"]:
        ref_psm = estimate.distribuicao_placebo(ctx["painel"], ficha, c["n_placebos"], c["seed"],
                                                estimador=matching.estimador_psm)
        ctx["referencia_placebo_psm"] = ref_psm
    pd_ = [float(x) for x in ref["estatisticas"]]
    return ResultadoEtapa(
        "ok" if ok else "aviso",
        f"{len(pd_)} placebos válidos de {c['n_placebos']} em {ref['segundos']} s; taxa de rejeição no "
        f"holdout = {hold:.1%}." if hold is not None else "Placebos insuficientes para medir calibração.",
        metricas={"n_placebos": c["n_placebos"], "validos": len(pd_), "falhas": ref["falhas"],
                  "segundos": ref["segundos"], "rejeicao_holdout": hold, "calibrado": ok,
                  "estatistica_placebo_mediana": round(float(sorted(pd_)[len(pd_) // 2]), 4) if pd_ else None},
        decisoes=[Decisao("fato", "Calibração dentro de 2%–10%." if ok else
                          "Calibração fora de 2%–10%: alerta A6 (saúde do pipeline).")])


def validacao_semissintetica(ctx: dict) -> ResultadoEtapa:
    """Cenários A (efeito plantado) e B (tendência pré plantada) sobre a base real."""
    if not _gate_ok(ctx):
        ctx["semissintetica"] = {"ok": False, "motivo": "não executada: gate de contrato falhou"}
        return _nao_executada()
    ficha = ficha_do_ctx(ctx)
    if int(ficha["decisoes"].get("validacao_semissintetica", {}).get("sementes", 1)) > 1:
        return _validacao_v2(ctx, ficha)
    res = _validacao_semissintetica(ctx["painel"], ficha)
    ctx["semissintetica"] = res
    a, b = res["A"], res["B"]
    contem = a["ic_inf"] <= res["efeito_plantado"] <= a["ic_sup"]
    met = {"seed": res["seed"], "efeito_plantado": res["efeito_plantado"],
           "A_efeito": round(a["efeito"], 4), "A_ic_inf": round(a["ic_inf"], 4),
           "A_ic_sup": round(a["ic_sup"], 4), "A_p_pre": round(a["p_pre"], 4), "A_nivel": a["nivel"],
           "A_passou": a["passou"], "B_p_pre": round(b["p_pre"], 5), "B_nivel": b["nivel"],
           "B_passou": b["passou"], "n_unidades_placebo": a["n_unidades"],
           "n_tratados_placebo": a["n_tratados"]}
    decisoes = [Decisao("fato", f"Cenário A: IC [{a['ic_inf']:.3f}; {a['ic_sup']:.3f}] "
                        f"{'contém' if contem else 'não contém'} {res['efeito_plantado']}; nível {a['nivel']}."),
                Decisao("fato", f"Cenário B: nível {b['nivel']} (p pré = {b['p_pre']:.4f}).")]
    if a["ic_inf"] <= 0 <= a["ic_sup"]:
        decisoes.append(Decisao("hipotese", "No cenário A o IC também contém zero: poder limitado para "
                                "efeitos de 5% com esta amostra."))
    if not res["ok"]:
        decisoes.append(Decisao("fato", "Validação reprovada: resultado real será inconclusivo."))
    return ResultadoEtapa(
        "ok" if res["ok"] else "aviso",
        "Validação semi-sintética aprovada (A e B)." if res["ok"] else "Validação semi-sintética reprovada.",
        metricas=met, decisoes=decisoes)


def _validacao_v2(ctx: dict, ficha: dict) -> ResultadoEtapa:
    ref = ctx.get("referencia_placebo")
    com_psm = ctx.get("psm") is not None
    res = _validacao_multissemente(ctx["painel"], ficha, ref["estatisticas"] if ref else None, com_psm)
    ctx["semissintetica"] = res
    met = {"sementes": res["sementes"], "taxa_minima": res["taxa_minima"], "taxa_A": res["taxa_A"],
           "taxa_B": res["taxa_B"], "A_rejeita_pre": res["A_rejeita_pre"],
           "A_ic_contem_plantado": res["A_ic_contem_plantado"], "efeito_plantado": res["efeito_plantado"]}
    if com_psm:
        met |= {"psm_taxa": res["psm_taxa"], "psm_balanceou_sementes": res["psm_balanceou"]}
    decisoes = [Decisao("fato", f"Cenário A passou em {res['taxa_A']:.0%} e B em {res['taxa_B']:.0%} das "
                        f"{res['sementes']} sementes (mínimo {res['taxa_minima']:.0%})."),
                Decisao("fato", f"No placebo A, o teste de pré-tendências rejeitou em {res['A_rejeita_pre']} de "
                        f"{res['sementes']} sementes.")]
    if com_psm:
        decisoes.append(Decisao("fato", f"PSM nos placebos: balanceou em {res['psm_balanceou']} sementes e "
                                f"recuperou o efeito plantado em {res['psm_taxa']:.0%}."))
    if not res["ok"]:
        decisoes.append(Decisao("fato", "Validação reprovada: resultado real será inconclusivo e não há baseline."))
    return ResultadoEtapa("ok" if res["ok"] else "aviso",
                          f"Validação em {res['sementes']} sementes: A {res['taxa_A']:.0%}, B {res['taxa_B']:.0%}"
                          f" ({'aprovada' if res['ok'] else 'reprovada'}).", metricas=met, decisoes=decisoes)


def pre_tendencias(ctx: dict) -> ResultadoEtapa:
    """Ajusta o modelo principal no dado real e testa as pré-tendências em conjunto."""
    if not _gate_ok(ctx):
        return _nao_executada()
    ficha = ficha_do_ctx(ctx)
    antes, depois, alpha = parametros_estimacao(ficha)
    y = ficha["decisoes"]["resultado_principal"]["valor"]
    est = estimate.estimar_ficha(ctx["painel"], y, ficha)
    ctx["estimativa"] = est
    pt = est["pre_teste"]
    ref = ctx.get("referencia_placebo")
    p_usado = estimate.p_calibrado(estimate.estatistica_pre(est), ref["estatisticas"]) if ref else pt["p_valor"]
    ctx["p_pre_usado"] = p_usado
    psm = ctx.get("psm")
    if psm and psm["gate"]["ok"] and ctx.get("referencia_placebo_psm"):
        psm["p_pre_calibrado"] = estimate.p_calibrado(estimate.estatistica_pre(psm["estimativa"]),
                                                      ctx["referencia_placebo_psm"]["estatisticas"])
    rejeita = p_usado is not None and p_usado < alpha
    es = est["event_study"]
    pre = es[es["rel_time"] < -1]
    sig = int(((pre["ic_inf"] > 0) | (pre["ic_sup"] < 0)).sum())
    tipo = "calibrado por placebo" if ref else "assintótico"
    return ResultadoEtapa(
        "aviso" if rejeita else "ok",
        f"Teste conjunto das pré-tendências (e = -{antes}..-2 {unidade_periodo(ficha)}), p {tipo} = {p_usado:.4f}.",
        metricas={"p_teste_conjunto": round(p_usado, 6), "tipo_teste": tipo,
                  "p_assintotico": round(pt["p_valor"], 6) if pt["p_valor"] is not None else None,
                  "F": round(pt["F"], 4) if pt["F"] is not None else None,
                  "restricoes": pt["q"], "n_unidades": pt["n"], "coef_pre_significativos": sig},
        decisoes=[Decisao("fato", "Pré-tendências conjuntamente diferentes de zero: nível máximo "
                          "associacao (critério de parada da ficha).") if rejeita else
                  Decisao("fato", "Teste não rejeita pré-tendências nulas (não prova tendências paralelas).")])


def estimacao(ctx: dict) -> ResultadoEtapa:
    """ATT agregado no dado real (principal e secundários)."""
    if "estimativa" not in ctx:
        return _nao_executada()
    ficha = ficha_do_ctx(ctx)
    antes, depois, alpha = parametros_estimacao(ficha)
    est = ctx["estimativa"]
    run_dir = Path(ctx["run_dir"])
    est["event_study"].to_csv(run_dir / "event_study.csv", index=False)
    secundarios = {}
    for y in ficha["decisoes"]["resultados_secundarios"]["valor"]:
        r = estimate.estimar_ficha(ctx["painel"], y, ficha)
        r["robustez"] = estimate.robustez(ctx["painel"], r, ficha, alpha)
        secundarios[y] = r
    ctx["secundarios"] = secundarios
    met = {"att": round(est["efeito"], 4), "ic95_inf": round(est["ic_inf"], 4),
           "ic95_sup": round(est["ic_sup"], 4), "se": round(est["se"], 4),
           "n_tratados": est["n_tratados"], "n_coortes": est["n_coortes"], "n_unidades": est["n_unidades"]}
    for y, r in secundarios.items():
        met[f"{y}_att"] = round(r["efeito"], 4)
        met[f"{y}_p_pre"] = round(r["pre_teste"]["p_valor"], 4)
    return ResultadoEtapa(
        "ok", f"ATT agregado (e = 0..{depois}) em {est['resultado']}: {est['efeito']:.4f} "
        f"[{est['ic_inf']:.4f}; {est['ic_sup']:.4f}]. Nível de conclusão definido na etapa relatório.",
        saidas={"event_study_csv": str(run_dir / "event_study.csv")}, metricas=met,
        decisoes=[Decisao("hipotese", "Parte da queda pode ser realocação contábil para agência de outro "
                          "município ou saldo zero por construção.")])


def robustez(ctx: dict) -> ResultadoEtapa:
    """Janela de 12 meses, sem capitais e (informativo) sem municípios que ficaram sem agência."""
    if "estimativa" not in ctx:
        return _nao_executada()
    ficha = ficha_do_ctx(ctx)
    antes, depois, alpha = parametros_estimacao(ficha)
    est = ctx["estimativa"]
    rob = estimate.robustez(ctx["painel"], est, ficha, alpha)
    ctx["robustez"] = rob
    p = ctx["painel"]
    zerados = set(p.loc[(p["eligible"] == 1) & (p["qa_zero_construcao"] == 1), "unit_id"])
    info = estimate.estimar_ficha(p, est["resultado"], ficha, excluir_unidades=zerados) if zerados else est
    s = estimate._resumo_curto(info) | {"excluidos": len(zerados), "n_coortes": info["n_coortes"]}
    ctx["sensibilidade_sem_zerados"] = s
    met = {}
    for nome, r in rob.items():
        met[f"{nome}_att"] = None if r.get("efeito") is None else round(r["efeito"], 4)
        if r.get("ic_inf") is not None:
            met[f"{nome}_ic"] = [round(r["ic_inf"], 4), round(r["ic_sup"], 4)]
    met.update({"info_sem_zerados_att": round(s["efeito"], 4),
                "info_sem_zerados_ic": [round(s["ic_inf"], 4), round(s["ic_sup"], 4)],
                "info_sem_zerados_p_pre": round(s["p_pre"], 4),
                "info_sem_zerados_excluidos": s["excluidos"]})
    sinais = [r["efeito"] for r in rob.values() if r.get("efeito") is not None]
    mantem = all((e < 0) == (est["efeito"] < 0) for e in sinais)
    return ResultadoEtapa(
        "ok" if mantem else "aviso",
        "Sinal do efeito mantido na robustez." if mantem else "Sinal do efeito muda na robustez.",
        metricas=met,
        decisoes=[Decisao("fato", f"Informativo, sem os {s['excluidos']} municípios que ficaram sem agência "
                          f"em algum mês: ATT {s['efeito']:.4f} [{s['ic_inf']:.4f}; {s['ic_sup']:.4f}], "
                          f"p pré = {s['p_pre']:.4f}."),
                  Decisao("recomendacao", "Comparar com a sensibilidade sem municípios zerados antes de "
                          "interpretar o tamanho do efeito principal.")])


# ---------------------------------------------------------------------------
# Nível, relatório e revisão
# ---------------------------------------------------------------------------

def _nivel_de(ctx: dict, ficha: dict, n_tratados: int | None, n_coortes: int | None,
              p_pre: float | None, efeito: float | None, robustez_efeitos: list) -> tuple[str, list[str]]:
    _, _, alpha = parametros_estimacao(ficha)
    suf = ficha.get("suficiencia", {})
    coortes_ok = n_tratados is not None and n_tratados >= int(suf.get("min_tratados", 1)) and \
        (n_coortes or 0) >= int(suf.get("min_coortes", 1))
    return estimate.nivel_conclusao(_gate_ok(ctx), bool(ctx.get("semissintetica", {}).get("ok", False)),
                                    coortes_ok, p_pre, efeito, robustez_efeitos, alpha)


def relatorio(ctx: dict) -> ResultadoEtapa:
    """Define o nível por regra, grava relatorio.md e o gráfico e prepara o run_fim."""
    ficha = ficha_do_ctx(ctx)
    est = ctx.get("estimativa")
    nivel, motivos = _nivel_de(
        ctx, ficha, est["n_tratados"] if est else None, est["n_coortes"] if est else None,
        ctx.get("p_pre_usado", est["pre_teste"]["p_valor"] if est else None), est["efeito"] if est else None,
        [r.get("efeito") for r in ctx.get("robustez", {}).values()])
    consistencia = consistencia_dr_psm(est, ctx.get("psm"))
    if consistencia["avaliada"] and not consistencia["consistente"] and nivel == "causal_candidata":
        nivel, motivos = "associacao", motivos + ["DR e PSM discordam: " + consistencia["motivo"]]
    run_dir = Path(ctx["run_dir"])
    if est is not None:
        estimate.grafico_event_study(est["event_study"], run_dir / "event_study.png",
                                     f"Fechamento de agências → {est['resultado']}", nivel)
    secundarios = {}
    for y, r in ctx.get("secundarios", {}).items():
        n_y = _nivel_de(ctx, ficha, r["n_tratados"], r["n_coortes"], r["pre_teste"]["p_valor"],
                        r["efeito"], [v.get("efeito") for v in r["robustez"].values()])[0]
        secundarios[y] = {"efeito": r["efeito"], "ic_inf": r["ic_inf"], "ic_sup": r["ic_sup"],
                          "p_pre": r["pre_teste"]["p_valor"], "nivel": n_y}
    s = ctx.get("sensibilidade_sem_zerados")
    sem_zerados = None
    if s:
        n_s = _nivel_de(ctx, ficha, s["n_tratados"], s["n_coortes"], s["p_pre"], s["efeito"], [s["efeito"]])[0]
        sem_zerados = s | {"nivel": n_s}
    versoes = {**ctx.get("versoes", {}), "ultimo_mes_dados": ctx.get("ultimo_mes_dados"),
               "hash_dados": ctx.get("hash_dados")}
    resultado = {
        "nivel": nivel, "motivos": motivos, "resultado": est["resultado"] if est else None,
        "efeito": est["efeito"] if est else None, "ic_inf": est["ic_inf"] if est else None,
        "ic_sup": est["ic_sup"] if est else None, "n_tratados": est["n_tratados"] if est else None,
        "n_coortes": est["n_coortes"] if est else None, "mensagem": report.MENSAGEM_NIVEL[nivel],
        "p_pre": ctx.get("p_pre_usado"), "tipo_teste": "calibrado" if ctx.get("referencia_placebo") else "assintotico",
        "consistencia_dr_psm": consistencia, "psm": resumo_psm(ctx.get("psm")),
        "calibracao": ctx.get("calibracao"),
        "validacao": {k: v for k, v in ctx.get("semissintetica", {}).items()
                      if k in ("ok", "sementes", "taxa_A", "taxa_B", "taxa_minima", "psm_taxa", "psm_ok",
                               "A_rejeita_pre", "seed")},
        "gate_ok": _gate_ok(ctx),
    }
    texto = report.gerar_relatorio({
        "run_id": ctx["run_id"], "pergunta": ficha["pergunta"], "triagem": ctx.get("triagem", {}),
        "versoes": versoes, "resultado": resultado,
        "pre_teste": est["pre_teste"] if est else None, "janela": est["janela"] if est else None,
        "robustez": ctx.get("robustez", {}), "secundarios": secundarios, "sem_zerados": sem_zerados,
        "gate": ctx.get("gate", {}), "semissintetica": ctx.get("semissintetica", {}),
        "resumo_painel": ctx.get("resumo_painel", {}), "revisar": decisoes_revisar(ficha),
        "meses_vazios": ctx.get("meses_vazios", []), "psm": resumo_psm(ctx.get("psm")),
        "consistencia": consistencia, "calibracao": ctx.get("calibracao"),
        "unidade_periodo": unidade_periodo(ficha),
    })
    (run_dir / "relatorio.md").write_text(texto, encoding="utf-8")
    ctx["resultado"] = resultado
    ctx["extras_fim"] = {"versoes": versoes, "resultado": resultado}
    return ResultadoEtapa(
        "ok", f"Nível de conclusão: {nivel}. Relatório gravado.",
        saidas={"relatorio": str(run_dir / "relatorio.md"),
                "event_study_png": str(run_dir / "event_study.png") if est else None},
        metricas={"nivel": nivel, "att": round(est["efeito"], 4) if est else None},
        decisoes=[Decisao("fato", f"Nível {nivel}: " + "; ".join(motivos))])


def resumo_psm(psm: dict | None) -> dict | None:
    """Resumo serializável do PSM para o log, o relatório e o painel."""
    if not psm:
        return None
    g, e = psm["gate"], psm["estimativa"]
    return {"balanceou": g["ok"], "smd_max_antes": g["smd_max_antes"], "smd_max_depois": g["smd_max_depois"],
            "tratados": g["n_tratados"], "pareados": g["n_pareados"], "descartados_frac": g["descartados_frac"],
            "tamanho_efetivo": g["ess"], "falhas": [c["detalhe"] for c in g["falhas"]],
            "efeito": e["efeito"] if e else None, "ic_inf": e["ic_inf"] if e else None,
            "ic_sup": e["ic_sup"] if e else None, "p_pre_calibrado": psm.get("p_pre_calibrado"),
            "balanceamento": psm["balanceamento"].to_dict(orient="records"), "por_coorte": psm["por_coorte"]}


def consistencia_dr_psm(est: dict | None, psm: dict | None) -> dict:
    """Mesmo sinal e ICs que se sobrepõem. Só avaliada quando o PSM balanceou."""
    if not est or not psm or not psm["gate"]["ok"] or not psm["estimativa"]:
        motivo = "PSM não balanceou: só o DR conta" if psm and not psm["gate"]["ok"] else "PSM não avaliado"
        return {"avaliada": False, "consistente": None, "motivo": motivo}
    e = psm["estimativa"]
    mesmo_sinal = (est["efeito"] < 0) == (e["efeito"] < 0)
    sobrepoe = est["ic_inf"] <= e["ic_sup"] and e["ic_inf"] <= est["ic_sup"]
    ok = mesmo_sinal and sobrepoe
    motivo = "mesmo sinal e ICs sobrepostos" if ok else \
        ("sinais opostos" if not mesmo_sinal else "ICs sem sobreposição")
    return {"avaliada": True, "consistente": ok, "motivo": motivo}


def revisao_humana(ctx: dict) -> ResultadoEtapa:
    """Sem aprovação humana registrada: a execução fica aguardando revisão."""
    revisar = decisoes_revisar(ficha_do_ctx(ctx))
    return ResultadoEtapa(
        "aviso", f"Aguardando revisão humana de {len(revisar)} decisões padrão e do resultado.",
        decisoes=[Decisao("pendente", "Aprovação metodológica do resultado e das decisões padrão da ficha.")])
