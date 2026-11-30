"""Gera runs/RELATORIO_EXECUCAO.md a partir dos artefatos gravados (nenhum número digitado).

Fontes: log da última execução real, log da última checagem recorrente, historico_efeitos.csv,
estado.json, avaliação da triagem (evals/) e runs/sensibilidade_semissintetica.json (se existir).

Uso:
    uv run python -m tools.relatorio_execucao --real runs/<run_id>/log.jsonl --recorrente runs/<run_id>/log.jsonl
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from tools.build_dashboard import extrair_resultado, extrair_versoes, ler_log
from tools.report import NIVEL_ROTULO, efeito_com_nivel
from tools.triage_eval import avaliar, carregar
from workflows.recorrencia import carregar_estado, ler_historico


def metricas_por_etapa(eventos: list[dict]) -> dict[str, dict]:
    """{etapa: {status, resumo, metricas, decisoes}} a partir dos eventos etapa_fim."""
    return {e["etapa"]: {"status": e.get("status"), "resumo": e.get("resumo", ""),
                         "metricas": e.get("metricas", {}), "decisoes": e.get("decisoes", []),
                         "duracao_ms": e.get("duracao_ms")}
            for e in eventos if e.get("evento") == "etapa_fim"}


def coletar(log_real: Path, log_recorrente: Path | None, historico: Path, estado: Path,
            sensibilidade: Path | None) -> dict:
    """Reúne tudo o que o relatório mostra."""
    ev = ler_log(log_real)
    ini = next(e for e in ev if e["evento"] == "run_inicio")
    fim = next((e for e in ev if e["evento"] == "run_fim"), {})
    d = {"run_id": ini["run_id"], "parametros": ini.get("parametros", {}), "status_run": fim.get("status"),
         "duracao_ms": fim.get("duracao_ms"), "versoes": extrair_versoes(ev),
         "resultado": extrair_resultado(ev), "etapas": metricas_por_etapa(ev),
         "historico": ler_historico(historico), "estado": carregar_estado(estado)}
    if log_recorrente and Path(log_recorrente).exists():
        er = ler_log(log_recorrente)
        d["recorrente"] = {"run_id": er[0]["run_id"],
                           "eventos": [e["evento"] for e in er],
                           "status": next((e.get("status") for e in er if e["evento"] == "run_fim"), None),
                           "sem_dado_novo": next((e for e in er if e["evento"] == "sem_dado_novo"), None)}
    d["triagem"] = avaliar(carregar(Path("evals/triage_respostas.yaml"), "respostas"),
                           carregar(Path("evals/triage_gabarito.yaml"), "casos"))
    if sensibilidade and Path(sensibilidade).exists():
        d["sensibilidade"] = json.loads(Path(sensibilidade).read_text(encoding="utf-8"))
    return d


def _f(v, n=3):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"{v:.{n}f}".replace(".", ",")


def escrever(d: dict) -> str:
    """Texto do relatório final."""
    E = d["etapas"]
    m = {k: v["metricas"] for k, v in E.items()}
    r = d["resultado"] or {}
    v = d["versoes"]
    L = ["# Relatório de execução — caso de agências (tarefas 1 a 13)", ""]
    L.append(f"Execução real de referência: `{d['run_id']}` · status `{d['status_run']}` · "
             f"duração {_f((d['duracao_ms'] or 0) / 1000, 0)} s · parâmetros {d['parametros']}")
    L.append("")

    L.append("## 1. O que rodou")
    L.append("")
    L.append("| Etapa | Status | Resumo |")
    L.append("| --- | --- | --- |")
    for nome, e in E.items():
        L.append(f"| `{nome}` | {e['status']} | {e['resumo'].replace('|', '/')} |")
    L.append("")
    L.append("Comandos da seção 8 executados: `uv run pytest`, runner `--modo real --inicio 2019-01 --fim ultimo "
             "--uf PE`, runner `--modo recorrente --uf PE`, `tools.build_dashboard` com o log real, e "
             "`scripts/rodar_recorrente.bat` (pelo `cmd`).")
    L.append("")

    L.append("## 2. Historiador (Parte A)")
    L.append("")
    b, q, c, t = m.get("baixar_dados", {}), m.get("qualidade_dados", {}), m.get("construir_dp", {}), \
        m.get("definir_tratamento", {})
    L.append(f"- Arquivos mensais disponíveis no intervalo: {b.get('meses_baixados')}; não publicados: "
             f"{b.get('meses_nao_publicados')}; **publicados sem nenhuma linha: {b.get('meses_vazios')}**.")
    L.append(f"- Linhas agência-mês (PE): {b.get('linhas_agencia_mes')}.")
    L.append(f"- Instituição-mês sem reporte: {q.get('instituicao_mes_sem_reporte')} "
             f"({q.get('instituicoes_com_nao_reporte')} instituições); agência-mês duplicadas: "
             f"{q.get('agencia_mes_duplicadas')}.")
    L.append(f"- Data Product município-mês: {c.get('municipios')} municípios, {c.get('meses')} meses, "
             f"{c.get('linhas')} linhas.")
    L.append(f"- **Fechamentos candidatos: {t.get('fechamentos')} em {t.get('municipios_com_fechamento')} "
             f"municípios**, distribuídos em {t.get('meses_com_fechamento')} meses; no pior mês, "
             f"{t.get('max_municipios_com_fechamento_no_mes')} municípios perderam agência.")
    L.append("- A série mês a mês (municípios com fechamento por mês) está em "
             "`notebooks/01_historiador_agencias.ipynb`.")
    L.append("")

    L.append("## 3. Triagem (Parte B)")
    L.append("")
    tr = d["triagem"]
    L.append(f"- Acerto de `caminho`: {tr['acertos']['caminho']}/{tr['n']} ({tr['acerto_caminho']:.0%}); "
             f"acerto de `agente_lider`: {tr['acertos']['agente_lider']}/{tr['n']} ({tr['acerto_agente_lider']:.0%}).")
    for e in tr["erros"]:
        L.append(f"- Erro na pergunta {e['id']} [{e['campo']}]: respondi `{e['respondido']}`, gabarito "
                 f"`{e['esperado']}` — {e['motivo_esperado']}")
    L.append("- As respostas foram gravadas e versionadas antes de abrir o gabarito e não foram corrigidas depois.")
    L.append("")

    L.append("## 4. Validação semi-sintética")
    L.append("")
    s = m.get("validacao_semissintetica", {})
    L.append(f"- Seed {s.get('seed')}, efeito plantado {s.get('efeito_plantado')}, "
             f"{s.get('n_unidades_placebo')} municípios sem fechamento, {s.get('n_tratados_placebo')} com data sorteada.")
    L.append(f"- Cenário A: efeito {_f(s.get('A_efeito'))} [{_f(s.get('A_ic_inf'))}; {_f(s.get('A_ic_sup'))}], "
             f"p pré = {_f(s.get('A_p_pre'), 4)}, nível `{s.get('A_nivel')}` → "
             f"{'passou' if s.get('A_passou') else 'falhou'}.")
    L.append(f"- Cenário B: p pré = {_f(s.get('B_p_pre'), 4)}, nível `{s.get('B_nivel')}` → "
             f"{'passou' if s.get('B_passou') else 'falhou'}.")
    se = d.get("sensibilidade")
    if se:
        L.append(f"- **Sensibilidade à seed (análise informativa, `runs/sensibilidade_semissintetica.json`):** "
                 f"com as seeds {se['seeds'][0]} a {se['seeds'][-1]}, a validação passa em {se['aprovadas']}/{se['n']}; "
                 f"A passa em {se['A_passou']}/{se['n']}, B em {se['B_passou']}/{se['n']}. No placebo A (sem "
                 f"pré-tendência plantada) o teste conjunto rejeita em {se['A_rejeita_pre']}/{se['n']} seeds, "
                 f"quando o esperado seria cerca de {se['alpha']:.0%}. O IC de A contém o efeito plantado em "
                 f"{se['A_ic_contem_plantado']}/{se['n']} e contém zero em {se['A_ic_contem_zero']}/{se['n']}.")
        L.append("- Leitura: o \"aprovado\" com a seed fixa não é robusto. O teste de pré-tendências rejeita demais "
                 "nesta base (coortes mensais com poucos municípios), e o estimador tem pouco poder para 5%.")
    L.append("")

    L.append("## 5. Efeito e nível de conclusão")
    L.append("")
    L.append(f"- {efeito_com_nivel(r.get('efeito'), r.get('ic_inf'), r.get('ic_sup'), r.get('nivel', 'inconclusivo'))} "
             f"(resultado `{r.get('resultado')}`, {r.get('n_tratados')} tratados, {r.get('n_coortes')} coortes).")
    L.append(f"- Por quê: {'; '.join(r.get('motivos', []))}.")
    L.append(f"- Em linguagem de negócio: {r.get('mensagem')}")
    rb = m.get("robustez", {})
    L.append(f"- Robustez: janela de 12 meses {_f(rb.get('janela_12m_att'))} {rb.get('janela_12m_ic')}; "
             f"sem a capital {_f(rb.get('sem_capitais_att'))} {rb.get('sem_capitais_ic')}.")
    L.append(f"- Sensibilidade informativa sem os {rb.get('info_sem_zerados_excluidos')} municípios que ficaram sem "
             f"agência em algum mês: efeito {_f(rb.get('info_sem_zerados_att'))} {rb.get('info_sem_zerados_ic')}, "
             f"p pré = {_f(rb.get('info_sem_zerados_p_pre'), 4)}.")
    es = m.get("estimacao", {})
    for y in ("y_log_dep_vista", "y_log_poupanca"):
        if f"{y}_att" in es:
            L.append(f"- Secundário `{y}`: efeito {_f(es[f'{y}_att'])}, p pré = {_f(es[f'{y}_p_pre'], 4)} "
                     "(nível no relatório da execução).")
    bc = m.get("base_causal", {})
    L.append(f"- **Ressalva principal:** {bc.get('tratados_que_ficaram_sem_agencia')} dos {bc.get('tratados')} "
             "tratados ficaram sem nenhuma agência e a ficha manda manter o zero; log(1 + 0) = 0 faz o efeito "
             "agregado parecer uma queda de quase 100%. O tamanho não é interpretável como perda econômica.")
    L.append(f"- Relatório da execução: `runs/{d['run_id']}/relatorio.md`; gráfico `runs/{d['run_id']}/event_study.png`.")
    L.append("")

    L.append("## 6. Modo recorrente")
    L.append("")
    est = d.get("estado") or {}
    L.append(f"- `runs/estado.json`: último mês {est.get('ultimo_mes_dados')}, run `{est.get('run_id')}`, "
             f"nível `{est.get('nivel')}`, carta `{est.get('status_carta')}`, {len(est.get('arquivos', {}))} "
             "arquivos com metadados guardados.")
    rc = d.get("recorrente")
    if rc:
        sd = rc.get("sem_dado_novo") or {}
        L.append(f"- Checagem recorrente `{rc['run_id']}`: eventos {rc['eventos']}, status `{rc['status']}` "
                 f"(último publicado {sd.get('ultimo_publicado')}, último usado {sd.get('ultimo_mes_dados')}).")
    L.append(f"- `runs/historico_efeitos.csv`: {len(d['historico'])} linha(s).")
    for h in d["historico"]:
        L.append(f"  - `{h['run_id']}` · dados até {h['ultimo_mes_dados']} · {NIVEL_ROTULO.get(h['nivel'], h['nivel'])} "
                 f"· efeito {_f(float(h['efeito']) if h['efeito'] else None)} · carta `{h['status_carta']}` · motivo `{h['motivo']}`")
    L.append("- Carta de controle: ainda **sem baseline**, porque nenhuma execução desta ficha chegou a "
             "`causal_candidata`; por isso o status é `atencao`.")
    L.append("- Próxima publicação do BCB pelo calendário (Comunicado 44.132/2025): jul–set em 30/11. O agendador "
             "mensal pega o trimestre novo na primeira checagem depois da publicação.")
    L.append("- Para agendar (não executado; a decisão é sua):")
    L.append("")
    L.append("```bat")
    L.append('schtasks /create /tn "harness-lab-estban" /tr "C:\\Users\\<usuario>\\projetos\\harness-lab\\harness-lab\\'
             'scripts\\rodar_recorrente.bat" /sc monthly /d 5 /st 09:00')
    L.append("```")
    L.append("")
    L.append("  O caminho tem `harness-lab\\harness-lab` porque o projeto está numa subpasta do repositório Git. "
             "O `uv` precisa estar no PATH do usuário da tarefa.")
    L.append("")

    L.append("## 7. Decisões `revisar: true`")
    L.append("")
    for dec in E.get("definir_estimando", {}).get("decisoes", []):
        L.append(f"- {dec['texto'].replace('Revisar decisão padrão — ', '')}")
    L.append("")
    L.append("Outras decisões novas, registradas como \"vigente, revisar\" em `docs/decisoes.md`: estimador e "
             "agregação, teste de pré-tendências com correção de Hotelling, desenho do placebo, modo real gravando "
             "no histórico e regra da carta de controle.")
    L.append("")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description="Gera runs/RELATORIO_EXECUCAO.md")
    ap.add_argument("--real", required=True)
    ap.add_argument("--recorrente", default=None)
    ap.add_argument("--problemas", default=None, help="arquivo markdown com a seção de problemas e versões")
    ap.add_argument("--saida", default="runs/RELATORIO_EXECUCAO.md")
    a = ap.parse_args()
    d = coletar(Path(a.real), Path(a.recorrente) if a.recorrente else None,
                Path("runs/historico_efeitos.csv"), Path("runs/estado.json"),
                Path("runs/sensibilidade_semissintetica.json"))
    texto = escrever(d)
    v = d["versoes"]
    texto += "\n## 9. Versões no cabeçalho do painel.html\n\n"
    for k in ("run_id", "ultimo_mes_dados", "hash_dados", "ficha_versao", "pipeline_versao",
              "contract_version", "git_commit"):
        texto += f"- `{k}`: {v.get(k)}\n"
    if a.problemas:
        texto = texto.replace("\n## 9.", "\n" + Path(a.problemas).read_text(encoding="utf-8") + "\n## 9.", 1)
    Path(a.saida).write_text(texto, encoding="utf-8")
    print(f"Relatório gravado em: {a.saida}")


if __name__ == "__main__":
    main()
