"""Orquestrador mínimo de estudos do harness-lab.

Executa as etapas de um workflow em ordem, aplica critérios de parada e grava um
log estruturado (JSONL) em runs/<run_id>/log.jsonl, que pode ser aberto no
painel orquestrador.html.

Uso:
    uv run python -m workflows.runner --modo real --inicio 2019-01 --fim ultimo --uf PE
    uv run python -m workflows.runner --modo demo-ok      # resultados fictícios para o painel
    uv run python -m workflows.runner --modo demo-parar

Regras do log:
    - Nunca registrar dados linha a linha nem identificadores individuais.
    - Nunca registrar o usuário do sistema nem caminhos pessoais.
    - Registrar apenas resumos, contagens, métricas, versões e decisões.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from workflows.tipos import Decisao, Etapa, ResultadoEtapa

RUNS_DIR = Path("runs")
SAIDA_SEM_DADO_NOVO = 10  # código de saída do modo recorrente quando não há dado novo
SAIDA_PAINEL = Path("painel.html")


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except Exception:
        return None


class LogExecucao:
    def __init__(self, caminho: Path, run_id: str) -> None:
        self.caminho = caminho
        self.run_id = run_id

    def emitir(self, evento: str, **campos) -> None:
        registro = {"ts": _agora(), "run_id": self.run_id, "evento": evento, **campos}
        with self.caminho.open("a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")


def executar(
    workflow: str,
    caso: str,
    pergunta: str,
    etapas: list[Etapa],
    finalidade: str,
    modo: str,
    ctx: dict | None = None,
    extras_inicio: dict | None = None,
) -> Path:
    """Executa as etapas em ordem e grava o log. `ctx` (se passado) é preenchido pelas etapas
    e fica disponível para quem chamou depois da execução."""
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    log = LogExecucao(run_dir / "log.jsonl", run_id)

    log.emitir(
        "run_inicio",
        workflow=workflow,
        caso=caso,
        pergunta=pergunta,
        finalidade=finalidade,
        modo=modo,
        git_commit=_git_commit(),
        python=platform.python_version(),
        etapas=[{"id": e.id, "nome": e.nome, "tipo": e.tipo} for e in etapas],
        **(extras_inicio or {}),
    )

    ctx = {} if ctx is None else ctx
    ctx.update({"caso": caso, "pergunta": pergunta, "artefatos": ctx.get("artefatos", {}),
                "run_id": run_id, "run_dir": run_dir, "log": log})
    status_run = "concluido"
    t_run = time.perf_counter()

    for ordem, etapa in enumerate(etapas, start=1):
        log.emitir(
            "etapa_inicio",
            etapa=etapa.id,
            ordem=ordem,
            nome=etapa.nome,
            tipo=etapa.tipo,
            componente=etapa.componente,
            versao=etapa.versao,
            entradas=etapa.entradas,
        )
        t0 = time.perf_counter()
        try:
            res = etapa.fn(ctx)
        except Exception as exc:  # noqa: BLE001 - registrar qualquer falha da etapa
            log.emitir(
                "etapa_fim",
                etapa=etapa.id,
                status="erro",
                duracao_ms=round((time.perf_counter() - t0) * 1000),
                resumo=f"{type(exc).__name__}: {exc}",
                traceback=traceback.format_exc(limit=5),
            )
            status_run = "erro"
            break

        log.emitir(
            "etapa_fim",
            etapa=etapa.id,
            status=res.status,
            duracao_ms=round((time.perf_counter() - t0) * 1000),
            resumo=res.resumo,
            saidas=res.saidas,
            metricas=res.metricas,
            decisoes=[asdict(d) for d in res.decisoes],
        )
        ctx.setdefault("status_etapas", {})[etapa.id] = res.status
        if res.status == "parar":
            status_run = "interrompido"
            break
        if etapa.tipo == "humano" and res.status != "ok":
            status_run = "aguardando_revisao"

    ctx["status_run"] = status_run
    log.emitir(
        "run_fim",
        status=status_run,
        duracao_ms=round((time.perf_counter() - t_run) * 1000),
        **ctx.get("extras_fim", {}),
    )
    return run_dir / "log.jsonl"


# ---------------------------------------------------------------------------
# Workflow do caso: fechamento de agências
# ---------------------------------------------------------------------------

DEFINICAO = [
    # id, nome, tipo, componente, versao, entradas
    ("receber_pergunta", "Receber a pergunta", "agente", "causal_triage", "1.0",
     ["evals/triage_respostas.yaml", "skills/causal_triage.md"]),
    ("definir_estimando", "Definir estimando", "skill", "causal_identification", "1.0",
     ["docs/fichas/agencias_credito_v1.yaml", "docs/decisoes.md"]),
    ("baixar_dados", "Baixar ESTBAN", "tool", "download_estban", "1.0", ["fonte: BCB/ESTBAN"]),
    ("qualidade_dados", "Avaliar qualidade dos dados", "gate", "data_quality_assessment", "1.0",
     ["data/raw/estban"]),
    ("construir_dp", "Construir Data Product", "tool", "build_municipio_mes", "1.0",
     ["data/raw/estban"]),
    ("definir_tratamento", "Definir tratamento e coortes", "gate", "treatment_definition", "1.0",
     ["dp_estban_municipio_mes"]),
    ("base_causal", "Construir base causal", "tool", "build_causal_panel", "1.0",
     ["dp_estban_municipio_mes", "fechamentos", "ficha"]),
    ("gate_contrato", "Gate de contrato", "gate", "validate_causal_panel", "1.0",
     ["causal_panel", "data_products/causal_panel.yaml"]),
    ("descritiva", "Análise descritiva", "tool", "generate_descriptive", "1.0",
     ["causal_panel"]),
    ("grupo_comparavel", "Grupo comparável (PSM por coorte)", "gate", "matching", "2.0",
     ["causal_panel"]),
    ("calibrar_teste", "Calibrar teste de pré-tendências", "gate", "pretrend_test_calibrado", "2.0",
     ["causal_panel"]),
    ("validacao_semissintetica", "Validação semi-sintética", "gate", "simulate", "1.0",
     ["causal_panel"]),
    ("pre_tendencias", "Avaliar pré-tendências", "gate", "event_study", "1.0",
     ["causal_panel"]),
    ("estimacao", "Estimar efeito (DiD escalonado)", "skill", "staggered_did", "1.0",
     ["causal_panel"]),
    ("robustez", "Robustez e placebos", "skill", "sensitivity_analysis", "1.0",
     ["causal_panel", "estimativas"]),
    ("relatorio", "Gerar relatório", "tool", "generate_report", "1.0",
     ["estimativas", "diagnosticos"]),
    ("revisao_humana", "Revisão humana", "humano", "analytical_review", "1.0", ["relatorio"]),
]


def _stub(etapa_id: str) -> Callable[[dict], ResultadoEtapa]:
    def fn(ctx: dict) -> ResultadoEtapa:
        return ResultadoEtapa(
            status="stub",
            resumo=f"Componente da etapa '{etapa_id}' ainda não implementado.",
        )

    return fn


def _demo(cenario: str) -> dict[str, ResultadoEtapa]:
    """Resultados fictícios para testar o painel. Nenhum número aqui é real."""
    D = Decisao
    r = {
        "receber_pergunta": ResultadoEtapa(
            "ok", "[DEMO] Pergunta recebida e associada ao workflow de impacto causal.",
            decisoes=[D("fato", "Pergunta classificada como avaliação de impacto de evento escalonado.")],
        ),
        "definir_estimando": ResultadoEtapa(
            "ok", "[DEMO] Estimando: ATT por coorte e tempo relativo.",
            saidas={"estimando": "ATT(g,t)", "unidade": "município-mês"},
            decisoes=[D("pendente", "Tratamento T1 (perde a última agência) vs T2 (perde ao menos uma).")],
        ),
        "baixar_dados": ResultadoEtapa(
            "ok", "[DEMO] 24 arquivos mensais baixados.",
            metricas={"arquivos": 24, "linhas_total": 412_000},
        ),
        "qualidade_dados": ResultadoEtapa(
            "aviso", "[DEMO] Meses com não-reporte detectados e marcados.",
            metricas={"instituicoes_com_nao_reporte": 2, "meses_afetados": 3, "duplicidades": 0},
            decisoes=[
                D("fato", "Não-reportes marcados com flag; não serão tratados como fechamento."),
                D("recomendacao", "Imputar lacunas internas por interpolação e comparar com exclusão."),
            ],
        ),
        "construir_dp": ResultadoEtapa(
            "ok", "[DEMO] dp_estban_municipio_mes construído.",
            saidas={"data_product": "dp_estban_municipio_mes", "versao_dados": "demo-0001"},
            metricas={"municipios": 645, "meses": 24},
        ),
        "definir_tratamento": ResultadoEtapa(
            "ok", "[DEMO] Fechamentos identificados e coortes formadas.",
            metricas={"municipios_tratados": 58, "coortes": 11, "reaberturas_excluidas": 4},
            decisoes=[D("hipotese", "Desaparecimento da agência do arquivo equivale a fechamento físico.")],
        ),
        "descritiva": ResultadoEtapa(
            "ok", "[DEMO] Tratados têm crédito médio pré-evento menor que controles.",
            decisoes=[D("fato", "Diferença de nível pré-tratamento entre grupos.")],
        ),
    }
    if cenario == "demo-parar":
        r["pre_tendencias"] = ResultadoEtapa(
            "parar", "[DEMO] Pré-tendências divergentes: identificação não sustentada.",
            metricas={"coef_pre_significativos": 3, "janela_pre": "t-6..t-1", "p_teste_conjunto": 0.004},
            decisoes=[
                D("fato", "Coeficientes pré-tratamento conjuntamente diferentes de zero."),
                D("recomendacao", "Condicionar em tendência prévia de crédito ou restringir controles a municípios similares."),
                D("pendente", "Escolher nova especificação antes de estimar o efeito."),
            ],
        )
    else:
        r["pre_tendencias"] = ResultadoEtapa(
            "ok", "[DEMO] Sem evidência de pré-tendências divergentes.",
            metricas={"coef_pre_significativos": 0, "p_teste_conjunto": 0.41},
            decisoes=[D("fato", "Teste não rejeita pré-tendências nulas (não prova tendências paralelas).")],
        )
        r["estimacao"] = ResultadoEtapa(
            "ok", "[DEMO] ATT agregado negativo sobre crédito.",
            metricas={"att_log_credito": -0.071, "ic95_inf": -0.118, "ic95_sup": -0.024},
            decisoes=[D("hipotese", "Parte do efeito pode ser realocação contábil para agência de outro município.")],
        )
        r["robustez"] = ResultadoEtapa(
            "aviso", "[DEMO] Efeito estável, exceto ao excluir capitais.",
            metricas={"especificacoes": 6, "estaveis": 5},
            decisoes=[D("recomendacao", "Investigar realocação contábil antes de interpretar como efeito econômico.")],
        )
        r["relatorio"] = ResultadoEtapa(
            "ok", "[DEMO] Relatório gerado.", saidas={"arquivo": "runs/<run_id>/relatorio.md"},
        )
        r["revisao_humana"] = ResultadoEtapa(
            "aviso", "[DEMO] Aguardando aprovação humana.",
            decisoes=[D("pendente", "Aprovação metodológica do resultado.")],
        )
    return r


def _etapas_reais() -> dict[str, Callable[[dict], ResultadoEtapa]]:
    from workflows import etapas_agencias as ea
    from workflows import etapas_investigador as ei

    return {
        "baixar_dados": ea.baixar_dados,
        "qualidade_dados": ea.qualidade_dados,
        "construir_dp": ea.construir_dp,
        "definir_tratamento": ea.definir_tratamento,
        "receber_pergunta": ei.receber_pergunta,
        "definir_estimando": ei.definir_estimando,
        "base_causal": ei.base_causal,
        "gate_contrato": ei.gate_contrato,
        "descritiva": ei.descritiva,
        "grupo_comparavel": ei.grupo_comparavel,
        "calibrar_teste": ei.calibrar_teste,
        "validacao_semissintetica": ei.validacao_semissintetica,
        "pre_tendencias": ei.pre_tendencias,
        "estimacao": ei.estimacao,
        "robustez": ei.robustez,
        "relatorio": ei.relatorio,
        "revisao_humana": ei.revisao_humana,
    }


def montar_etapas(modo: str) -> list[Etapa]:
    demo = _demo(modo) if modo.startswith("demo") else {}
    reais = _etapas_reais() if modo in {"real", "recorrente"} else {}
    etapas = []
    for id_, nome, tipo, comp, versao, entradas in DEFINICAO:
        if id_ in reais:
            fn = reais[id_]
        elif id_ in demo:
            res = demo[id_]
            fn = lambda ctx, res=res: res
        else:
            fn = _stub(id_)
        etapas.append(Etapa(id_, nome, tipo, comp, versao, fn, entradas))
    return etapas


PERGUNTA = "O fechamento de agências reduz o crédito no município?"


def rodar_real(inicio: str, fim: str, uf: str | None, finalidade: str,
               modo: str = "real", ctx: dict | None = None,
               ficha: str | None = None) -> tuple[Path, dict]:
    """Roda o pipeline com dados reais. Devolve (caminho do log, ctx preenchido)."""
    from tools.causal_panel import carregar_ficha
    from workflows.etapas_investigador import FICHA_PADRAO, pipeline_versao

    ctx = {} if ctx is None else ctx
    ctx["params"] = {"inicio": inicio, "fim": fim, "uf": uf, "ficha": str(ficha or FICHA_PADRAO)}
    f = carregar_ficha(ctx["params"]["ficha"])
    versoes = {"ficha_versao": f["ficha_versao"], "pipeline_versao": pipeline_versao(),
               "contract_version": str(f.get("contract_version"))}
    caminho = executar(
        workflow="impacto_fechamento_agencias",
        caso="agencias",
        pergunta=PERGUNTA,
        etapas=montar_etapas(modo),
        finalidade=finalidade,
        modo=modo,
        ctx=ctx,
        extras_inicio={"parametros": dict(ctx["params"]), "versoes": versoes},
    )
    return caminho, ctx


def registrar(ctx: dict, motivo: str) -> dict | None:
    """Acrescenta a execução ao histórico e atualiza o estado (só se o relatório saiu)."""
    from workflows import recorrencia

    if "resultado" not in ctx:
        return None
    if int(ctx.get("ficha", {}).get("decisoes", {}).get("validacao_semissintetica", {}).get("sementes", 1)) > 1:
        b = recorrencia.gravar_baseline(ctx)
        ctx["baseline"] = b
        ctx["log"].emitir("baseline_criada" if b["criada"] else "baseline_nao_criada",
                          motivos=b["motivos"], existente=b["existente"])
    linha = recorrencia.registrar_execucao(ctx, _git_commit(), motivo)
    ctx["log"].emitir("historico_registrado", **{k: linha[k] for k in (
        "ultimo_mes_dados", "nivel", "efeito", "status_carta", "motivo", "explicacao_carta")})
    return linha


def rodar_recorrente(uf: str | None = None, ficha: str | None = None) -> tuple[str, Path]:
    """Modo recorrente: roda o pipeline completo só se o BCB publicou (ou revisou) dados.

    Usa sempre a mesma ficha congelada (início e UF vêm da ficha, salvo --uf explícito).
    Devolve (ação, caminho do log).
    """
    from tools import estban
    from tools.causal_panel import carregar_ficha
    from workflows import recorrencia
    from workflows.etapas_investigador import FICHA_PADRAO

    ficha = str(ficha or FICHA_PADRAO)
    f = carregar_ficha(ficha)
    inicio = f["dados"]["inicio"]
    uf = uf or f["dados"].get("uf")
    lista = estban.list_files("agencia")
    estado = recorrencia.carregar_estado()
    decisao = recorrencia.decidir(lista, estado, inicio)

    if decisao["acao"] == "sem_dado_novo":
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        run_dir = RUNS_DIR / run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        log = LogExecucao(run_dir / "log.jsonl", run_id)
        log.emitir("run_inicio", workflow="impacto_fechamento_agencias", caso="agencias",
                   pergunta=PERGUNTA, finalidade="execucao recorrente", modo="recorrente",
                   git_commit=_git_commit(),
                   python=platform.python_version(), etapas=[],
                   parametros={"inicio": inicio, "uf": uf, "ficha": ficha})
        log.emitir("sem_dado_novo", ultimo_publicado=decisao["ultimo_publicado"],
                   ultimo_mes_dados=estado["ultimo_mes_dados"], hash_dados=estado.get("hash_dados"),
                   resumo="Nenhum mês novo nem arquivo republicado desde a última execução.")
        log.emitir("run_fim", status="sem_dado_novo", duracao_ms=0)
        return "sem_dado_novo", run_dir / "log.jsonl"

    if decisao["refs_alterados"]:
        recorrencia.invalidar_cache(decisao["refs_alterados"], lista, estban.RAW_DIR)
    ctx: dict = {"lista": lista, "decisao_recorrente": decisao}
    caminho, ctx = rodar_real(inicio, "ultimo", uf, "execucao recorrente", modo="recorrente",
                              ctx=ctx, ficha=ficha)
    motivo = recorrencia.motivo_final(decisao, estado, ctx.get("hash_dados", ""))
    registrar(ctx, motivo)
    atualizar_painel(caminho)
    return "executado", caminho


def resumo_estado() -> str:
    """'run_id|ultimo_mes_dados|nivel' do runs/estado.json (para a mensagem de commit)."""
    from workflows import recorrencia

    e = recorrencia.carregar_estado() or {}
    return f"{e.get('run_id', '')}|{e.get('ultimo_mes_dados', '')}|{e.get('nivel', '')}"


def atualizar_painel(log: Path) -> Path:
    """Regenera painel.html a partir do log (chamado ao fim de toda execução real)."""
    from tools.build_dashboard import build_dashboard

    return build_dashboard(log)


def main() -> None:
    p = argparse.ArgumentParser(description="Executa o workflow do caso de agências.")
    p.add_argument("--modo", choices=["stub", "demo-ok", "demo-parar", "real", "recorrente"],
                   default="stub")
    p.add_argument("--inicio", default="2019-01", help="AAAA-MM (modo real)")
    p.add_argument("--fim", default="ultimo", help="AAAA-MM ou 'ultimo' (modo real)")
    p.add_argument("--uf", default=None, help="UF, ex.: PE (modo real)")
    p.add_argument("--ficha", default=None, help="ficha congelada (padrão: a ficha ativa)")
    p.add_argument("--finalidade", default="teste do orquestrador")
    p.add_argument("--resumo-estado", action="store_true",
                   help="imprime run_id|ultimo_mes_dados|nivel do runs/estado.json e sai")
    a = p.parse_args()

    if a.resumo_estado:
        print(resumo_estado())
        return
    if a.modo == "recorrente":
        acao, caminho = rodar_recorrente(a.uf, a.ficha)
        print(f"Log gravado em: {caminho}")
        if acao == "sem_dado_novo":
            print("Sem dado novo: nada a executar.")
            sys.exit(SAIDA_SEM_DADO_NOVO)
        print(f"Painel atualizado: {SAIDA_PAINEL}")
        return

    if a.modo == "real":
        caminho, ctx = rodar_real(a.inicio, a.fim, a.uf, a.finalidade, ficha=a.ficha)
        registrar(ctx, "execucao_manual")
        print(f"Painel atualizado: {atualizar_painel(caminho)}")
    else:
        caminho = executar(
            workflow="impacto_fechamento_agencias",
            caso="agencias",
            pergunta=PERGUNTA,
            etapas=montar_etapas(a.modo),
            finalidade=a.finalidade,
            modo=a.modo,
        )
    print(f"Log gravado em: {caminho}")


if __name__ == "__main__":
    main()
