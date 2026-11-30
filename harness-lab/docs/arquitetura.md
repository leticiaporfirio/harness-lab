# Arquitetura do lab

Cada componente tem uma responsabilidade. Se um componente começa a fazer o trabalho de outro, é sinal de desenho errado.

| Componente | Responsabilidade | Neste repo |
|---|---|---|
| **Knowledge Base** | O que o agente precisa saber: definições, fontes, decisões, literatura | `docs/` |
| **Skill** | Como conduzir uma atividade: etapas, critérios de decisão, validações, limitações | `skills/*.md` |
| **Tool** | O que executa: código testável e versionado | `tools/*.py` + `tests/` |
| **Data Product** | Dado estável e documentado, desacoplado do arquivo físico de origem | `data_products/` |
| **Data Contract** | Especificação do Data Product: campos, tipos, granularidade, chaves, regras de qualidade | `data_products/*.yaml` |
| **Workflow** | Sequência e orquestração de Skills e Tools, com pontos de parada | `workflows/` |
| **Agente** | Interpreta a pergunta, escolhe o workflow, coordena e reporta | Claude Code + `CLAUDE.md` |
| **MCP** | Padrão de interface para expor Tools/recursos. Só usar se trouxer ganho de integração | ainda não usado |
| **Harness** | Ambiente que executa, controla e registra | aqui: VS Code + Claude Code em modo Manual + Git |

## Camadas de dados

1. Fonte original: CSVs da ESTBAN em `data/raw/`.
2. Integração: Tools de download, leitura, padronização de layout e encoding.
3. Data Product: `dp_estban_municipio_mes` (e, se preciso, `dp_estban_agencia_mes`, `dp_eventos_fechamento`).
4. Base analítica: painel específico da pergunta (tratamento, coorte, tempo relativo, covariáveis).
5. Consumo: Skills e Tools de estimação e diagnóstico.

Mudança **técnica** na fonte (nome de coluna, layout) → absorvida na camada de integração.
Mudança **semântica** (definição de fechamento, de tratamento) → revisar contrato, população e método.

## Formato de uma Skill

Cada arquivo em `skills/` deve ter: objetivo, pré-condições, entradas, etapas, critérios de decisão,
validações, limitações, saídas esperadas e quando **parar**.

## Skills previstas para o caso

- `data_quality_assessment` — cobertura, não-reporte, duplicidades, mudanças de layout
- `treatment_definition` — identificação de fechamentos, regra de reabertura, coortes
- `causal_identification` — estimando, grupo de comparação, hipóteses
- `staggered_did` — Callaway & Sant'Anna / Sun & Abraham, Goodman-Bacon
- `event_study` — pré-tendências e dinâmica
- `sensitivity_analysis` — robustez e placebos
- `analytical_review` — revisão final: o que os dados sustentam e o que não sustentam

## Tools previstas

`download_estban`, `read_estban`, `flag_nonreport`, `build_municipio_mes`, `detect_closures`,
`build_analysis_panel`, `estimate_staggered_did`, `generate_event_study`, `run_placebo`,
`plant_synthetic_effect`, `generate_report`.
