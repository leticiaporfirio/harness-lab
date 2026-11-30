"""Relatório da execução em linguagem de negócio (seção 2 do brief).

Regra de comunicação: o número do efeito nunca aparece sem o nível de conclusão ao lado.
Todo número vem do dicionário montado pelo runner a partir da execução; nada é digitado aqui.
"""

from __future__ import annotations

import math

NIVEL_ROTULO = {"causal_candidata": "Causal candidata", "associacao": "Associação",
                "inconclusivo": "Inconclusivo"}
MENSAGEM_NIVEL = {
    "causal_candidata": "Os dados sustentam que a ação causou o efeito, dentro das hipóteses descritas.",
    "associacao": "As coisas andaram juntas, mas não dá para afirmar que foi por causa da ação.",
    "inconclusivo": "Os dados não permitem responder.",
}
PODE_DECIDIR = {"causal_candidata": "Sim, com as ressalvas escritas.",
                "associacao": "Não sozinha; sugere teste controlado.", "inconclusivo": "Não."}


def _n(v, d: int = 3) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"{v:.{d}f}".replace(".", ",")


def _pct(v) -> str:
    """Efeito em log → variação percentual aproximada no saldo."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"{100 * (math.exp(v) - 1):+.1f}%".replace(".", ",")


def efeito_com_nivel(efeito, ic_inf, ic_sup, nivel: str) -> str:
    """Formata efeito + IC sempre acompanhado do nível."""
    rot = NIVEL_ROTULO.get(nivel, nivel)
    if efeito is None:
        return f"**{rot}** — efeito não estimado"
    return (f"**{rot}** — efeito {_n(efeito)} em log (≈ {_pct(efeito)} no saldo), "
            f"IC 95% {_n(ic_inf)} a {_n(ic_sup)}")


def gerar_relatorio(d: dict) -> str:
    """Monta o relatorio.md a partir do dicionário da execução."""
    r = d["resultado"]
    nivel = r["nivel"]
    v = d.get("versoes", {})
    tri = d.get("triagem", {})
    L = []
    L.append(f"# Relatório — {d['pergunta']}")
    L.append("")
    L.append(f"Execução `{d['run_id']}` · dados até {v.get('ultimo_mes_dados', '—')} · "
             f"ficha `{v.get('ficha_versao', '—')}` · pipeline `{v.get('pipeline_versao', '—')}` · "
             f"contrato `{v.get('contract_version', '—')}`")
    L.append("")
    L.append("## Resposta para o negócio")
    L.append("")
    L.append("| | |")
    L.append("| --- | --- |")
    L.append(f"| Tipo de resposta | Estudo causal (triagem: `{tri.get('caminho', '—')}`, "
             f"líder `{tri.get('agente_lider', '—')}`) |")
    L.append(f"| Nível de conclusão | {NIVEL_ROTULO[nivel]} |")
    L.append(f"| O que significa | {MENSAGEM_NIVEL[nivel]} |")
    L.append(f"| Pode embasar decisão? | {PODE_DECIDIR[nivel]} |")
    L.append(f"| Efeito no crédito (com nível) | {efeito_com_nivel(r['efeito'], r['ic_inf'], r['ic_sup'], nivel)} |")
    L.append(f"| Tamanho da evidência | {r.get('n_tratados', '—')} municípios tratados em "
             f"{r.get('n_coortes', '—')} meses de fechamento |")
    L.append("")
    L.append("**Por que este nível:** " + "; ".join(r.get("motivos", [])) + ".")
    L.append("")
    L.append(f"Mensagem da triagem ao solicitante: “{tri.get('mensagem_ao_solicitante', '—')}”")
    L.append("")

    L.append("## Ressalvas")
    L.append("")
    rp = d.get("resumo_painel", {})
    sz = d.get("sem_zerados")
    ressalvas = []
    if rp:
        ressalvas.append(
            f"**Zero por construção domina o tamanho do efeito.** {rp.get('tratados_que_ficaram_sem_agencia')} "
            f"dos {rp.get('tratados')} municípios tratados ficaram sem nenhuma agência; nesses meses o saldo "
            "registrado é zero porque não há agência para registrar, e log(1 + 0) = 0. A regra da ficha manda "
            "manter o zero. Por isso o efeito em log é muito grande e não deve ser lido como queda econômica.")
    if sz:
        ressalvas.append(
            f"Sensibilidade informativa (não muda o nível principal): sem os {sz['excluidos']} municípios que "
            f"ficaram sem agência em algum mês, {efeito_com_nivel(sz['efeito'], sz['ic_inf'], sz['ic_sup'], sz['nivel'])}; "
            f"p do teste de pré-tendências = {_n(sz['p_pre'], 4)}.")
    pt = d.get("pre_teste")
    p_usado = r.get("p_pre") if r.get("p_pre") is not None else (pt or {}).get("p_valor")
    if pt and p_usado is not None:
        tipo = "calibrado por placebo" if r.get("tipo_teste") == "calibrado" else "assintótico"
        ressalvas.append(f"Teste conjunto das pré-tendências ({pt['q']} coeficientes antes do fechamento, "
                         f"{pt['n']} municípios), p {tipo} = {_n(p_usado, 4)}. "
                         + ("Os municípios que perderam agência já vinham diferentes antes do fechamento."
                            if p_usado < 0.05 else "Não rejeita pré-tendências nulas (isso não prova "
                            "tendências paralelas)."))
    if r.get("efeito") is not None and r.get("ic_inf") is not None and r["ic_inf"] <= 0 <= r["ic_sup"]:
        ressalvas.append("**O intervalo de confiança do efeito inclui zero:** com estes dados não dá para "
                         "distinguir o efeito de nenhum efeito.")
    if rp.get("elegiveis_com_fechamento_antes_tratamento"):
        ressalvas.append(f"{rp['elegiveis_com_fechamento_antes_tratamento']} municípios elegíveis tiveram "
                         "fechamento em 2019–2020 e entram no grupo de comparação.")
    if d.get("meses_vazios"):
        ressalvas.append("Mês(es) publicado(s) pelo BCB sem dados: " + ", ".join(d["meses_vazios"])
                         + ". Ficam fora do painel; fechamentos do intervalo aparecem no mês seguinte.")
    ressalvas.append("Fechamento é inferido pelo desaparecimento da agência do arquivo (hipótese). Fusões, "
                     "troca de código e conversão em posto podem aparecer como fechamento; fechamento durante "
                     "janela de não-reporte não é detectado.")
    ressalvas.append("A queda pode ser realocação contábil da carteira para agência de outro município, "
                     "não perda econômica de crédito (pergunta 11 da triagem, ainda não estudada).")
    L += [f"- {x}" for x in ressalvas]
    L.append("")

    L.append("## Diagnósticos")
    L.append("")
    g = d.get("gate", {})
    L.append(f"**Gate de contrato:** {'aprovado' if g.get('ok') else 'reprovado'}")
    L.append("")
    for regra in g.get("regras", []):
        L.append(f"- {'✔' if regra['ok'] else '✘'} `{regra['regra']}` — {regra['detalhe']}")
    L.append("")
    cal = d.get("calibracao")
    if cal:
        L.append(f"**Calibração do teste de pré-tendências:** {cal['validos']} placebos válidos de "
                 f"{cal['n_placebos']} ({cal['segundos']} s); rejeição no holdout = "
                 f"{_n(100 * cal['holdout'], 1) if cal['holdout'] is not None else '—'}% "
                 f"({'dentro' if cal['ok'] else 'fora'} de 2%–10%).")
        L.append("")
    ps = d.get("psm")
    if ps:
        L.append(f"**Grupo comparável (PSM por coorte):** {'balanceou' if ps['balanceou'] else 'não balanceou'}. "
                 f"|SMD| máximo {_n(ps['smd_max_antes'])} antes e {_n(ps['smd_max_depois'])} depois; "
                 f"{ps['pareados']} de {ps['tratados']} tratados pareados "
                 f"({_n(100 * ps['descartados_frac'], 0)}% descartados); tamanho efetivo da comparação "
                 f"{_n(ps['tamanho_efetivo'], 1)}.")
        for f in ps.get("falhas", []):
            L.append(f"- ✘ {f}")
        if ps.get("efeito") is not None:
            L.append(f"- Efeito no grupo pareado: {_n(ps['efeito'])} [{_n(ps['ic_inf'])}; {_n(ps['ic_sup'])}]"
                     + ("" if ps["balanceou"] else " — **não entra no resultado** (não balanceou)"))
        c = d.get("consistencia") or {}
        L.append(f"- DR × PSM: {c.get('motivo', '—')}.")
        L.append("")
    ss = d.get("semissintetica", {})
    if "taxa_A" in ss:
        L.append(f"**Validação semi-sintética ({ss['sementes']} sementes):** "
                 f"{'aprovada' if ss['ok'] else 'reprovada'} — cenário A passou em {_n(100 * ss['taxa_A'], 0)}%, "
                 f"B em {_n(100 * ss['taxa_B'], 0)}% (mínimo {_n(100 * ss['taxa_minima'], 0)}%); no placebo A o "
                 f"teste rejeitou em {ss['A_rejeita_pre']} sementes"
                 + (f"; PSM recuperou o efeito plantado em {_n(100 * ss['psm_taxa'], 0)}% "
                    f"(balanceou em {ss['psm_balanceou']} sementes)" if "psm_taxa" in ss else "") + ".")
        L.append("")
    L.append(f"**Validação semi-sintética:** {'aprovada' if ss.get('ok') else 'reprovada'}"
             + (f" (seed {ss['seed']}, efeito plantado {_n(ss['efeito_plantado'], 2)})" if "seed" in ss else
                f" — {ss.get('motivo', '')}"))
    L.append("")
    for c in ("A", "B"):
        if c in ss:
            x = ss[c]
            L.append(f"- Cenário {c}: efeito {_n(x['efeito'])} [{_n(x['ic_inf'])}; {_n(x['ic_sup'])}], "
                     f"p pré = {_n(x['p_pre'], 4)}, nível `{x['nivel']}` → {'passou' if x['passou'] else 'falhou'} "
                     f"({x['n_unidades']} municípios, {x['n_tratados']} com tratamento sorteado)")
    L.append("")
    rob = d.get("robustez", {})
    if rob:
        L.append("**Robustez (entra na regra do nível):**")
        L.append("")
        for nome, x in rob.items():
            if x.get("efeito") is None:
                L.append(f"- {nome}: {x.get('nota', 'não calculada')}")
            else:
                extra = f" (excluídas: {', '.join(x['excluidas'])})" if x.get("excluidas") else ""
                L.append(f"- {nome}: efeito {_n(x['efeito'])} [{_n(x['ic_inf'])}; {_n(x['ic_sup'])}], "
                         f"p pré = {_n(x.get('p_pre'), 4)}{extra}")
        L.append("")
    sec = d.get("secundarios", {})
    if sec:
        L.append("**Resultados secundários:**")
        L.append("")
        for y, x in sec.items():
            L.append(f"- `{y}`: {efeito_com_nivel(x['efeito'], x['ic_inf'], x['ic_sup'], x['nivel'])}; "
                     f"p pré = {_n(x['p_pre'], 4)}")
        L.append("")
        L.append("Os secundários têm a mesma ressalva do principal: o saldo vai a zero por construção nos "
                 "municípios que ficam sem agência, o que infla o efeito em log. O nível vale para a direção "
                 "do efeito dentro das hipóteses, não para o tamanho.")
        L.append("")
    if d.get("janela"):
        L.append(f"Event study: janela de {d['janela']['antes']} meses antes a {d['janela']['depois']} meses "
                 "depois; gráfico em `event_study.png` e coeficientes em `event_study.csv` nesta pasta.")
        L.append("")

    L.append("## Decisões padrão a revisar (`revisar: true`)")
    L.append("")
    L.append("Nenhuma destas decisões foi aprovada por um humano. Mudar qualquer uma exige nova versão "
             "da ficha (v2) e nova baseline.")
    L.append("")
    L += [f"- {x}" for x in d.get("revisar", [])]
    L.append("")
    L.append("## Versões")
    L.append("")
    for k in ("ultimo_mes_dados", "hash_dados", "ficha_versao", "pipeline_versao", "contract_version"):
        L.append(f"- `{k}`: {v.get(k, '—')}")
    L.append("")
    return "\n".join(L)
