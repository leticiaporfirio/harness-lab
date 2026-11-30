<p align="center">
  <img src="assets/banner.svg" alt="harness-lab — análise causal assistida por agente" width="100%">
</p>

<h1 align="center">harness-lab</h1>

<p align="center"><b>Laboratório de análise causal assistida por agente: da fonte pública ao resultado causal, com gate, validação e monitoramento recorrente</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" alt="python 3.11+">
  <img src="https://img.shields.io/badge/ambiente-uv-DE5FE9" alt="uv">
  <img src="https://img.shields.io/badge/dados-ESTBAN%20%C2%B7%20BCB-0F6E56" alt="dados ESTBAN BCB">
  <img src="https://img.shields.io/badge/m%C3%A9todo-Callaway%20%26%20Sant'Anna-534AB7" alt="Callaway & Sant'Anna">
  <img src="https://img.shields.io/badge/estimador-DR%20%2B%20PSM-7C3AED" alt="DR + PSM">
  <img src="https://img.shields.io/badge/pipeline-impacto__agencias%402.0.0-854F0B" alt="pipeline 2.0.0">
  <img src="https://img.shields.io/badge/contrato-causal__panel%202.0.0-993C1D" alt="contrato 2.0.0">
  <img src="https://img.shields.io/badge/testes-pytest-0A9EDC?logo=pytest&logoColor=white" alt="pytest">
</p>

---

## O que é

O **harness-lab** é um protótipo de arquitetura para **análises causais conduzidas por agentes**, em que
cada peça tem uma responsabilidade clara: *Knowledge Base*, *Skills*, *Tools*, *Data Products*,
*Workflow* e *Agente*. A ideia central é que o agente **não declara causalidade sozinho**: toda
conclusão passa por uma ficha congelada, um gate de contrato, uma validação semi-sintética e
diagnósticos, e sai com um **nível de conclusão** escrito em linguagem de negócio.

O caso de estudo usa só dados públicos:

> **O fechamento de agências bancárias reduz o crédito no município?**
> Fonte: ESTBAN (Estatística Bancária Mensal por Município, Banco Central do Brasil), recorte de Pernambuco, desde jan/2019.

Um único comando leva o caso **da fonte pública ao resultado causal**, e o mesmo pipeline roda de novo
sozinho quando o Banco Central publica dados novos (a publicação é trimestral).

## Os agentes

| Agente | Papel | Pergunta típica | Estado |
| --- | --- | --- | --- |
| **Triagem** | Decide se o pedido é causal, qual caminho seguir e quem lidera | "Isto é efeito de uma ação, ou histórico, previsão, segmentação, mercado?" | ✅ `skills/causal_triage.md` |
| **Historiador** | Dado real limpo, do download ao painel município-mês | "Quantos municípios perderam agência, por mês?" | ✅ `tools/estban.py` |
| **Investigador** | Estudo causal honesto, com nível de conclusão | "O fechamento reduz o crédito?" | ✅ `tools/estimate.py`, `tools/matching.py` |
| **Monitor de lift** | Acompanha o efeito a cada publicação e emite alertas | "A decisão continua entregando o lift esperado?" | 🚧 em construção |
| Futurista · Conector · Concorrência | Previsão, segmentação e mercado | "Quem vai perder a próxima agência?" | 💤 só na triagem |

A triagem devolve um de seis caminhos: `biblioteca`, `outro_agente`, `reformular`, `recusar`,
`descritiva_com_ressalva` ou `estudo_causal`. Ela é avaliada contra um gabarito em `evals/`.

## Como funciona

```mermaid
flowchart TD
    F["Fonte: ESTBAN (BCB)<br/>publicada por trimestre"] --> H["Historiador<br/>leitura, qualidade, município-mês"]
    H --> FE["Fechamentos e coortes"]
    Q["Pergunta do negócio"] --> TR{"Triagem<br/>4 perguntas"}
    TR -- "estudo_causal" --> FI["Ficha congelada<br/>decisões explícitas"]
    FE --> BC["Base causal<br/>contrato causal_panel"]
    FI --> BC
    BC --> G{"Gate de contrato"}
    G -- "falha" --> INC["Inconclusivo<br/>com motivo"]
    G -- "passa" --> PS["Grupo comparável<br/>PSM por coorte"]
    PS --> CAL["Teste de pré-tendências<br/>calibrado por placebo"]
    CAL --> SS{"Validação semi-sintética<br/>recupera o efeito plantado?"}
    SS -- "não" --> INC
    SS -- "sim" --> ES["Estimação no dado real<br/>CS duplamente robusto + event study"]
    ES --> NV["Nível de conclusão por regra"]
    NV --> RL["Relatório + painel.html"]
    INC --> RL
    RL --> HI["Histórico de efeitos<br/>carta de controle"]
    NOVO["Nova publicação do BCB"] -. "dispara" .-> H

    classDef a fill:#E1F5EE,stroke:#0F6E56,color:#085041
    classDef b fill:#FAECE7,stroke:#993C1D,color:#712B13
    classDef c fill:#EEEDFE,stroke:#534AB7,color:#3C3489
    classDef d fill:#FAEEDA,stroke:#854F0B,color:#633806
    class H,FE a
    class Q,TR b
    class FI,BC,G,PS,CAL,SS,ES,NV,INC,RL c
    class HI,NOVO d
```

## O que o solicitante recebe

O número do efeito **nunca aparece sem o nível de conclusão ao lado**.

| Nível | Em linguagem de negócio | Pode embasar decisão? |
| --- | --- | --- |
| 🟢 **Causal candidata** | "Os dados sustentam que a ação causou o efeito, dentro das hipóteses descritas." | Sim, com as ressalvas escritas |
| 🟡 **Associação** | "As coisas andaram juntas, mas não dá para afirmar que foi por causa da ação." | Não sozinha; sugere teste controlado |
| ⚪ **Inconclusivo** | "Os dados não permitem responder." | Não |

O nível sai de uma regra, não de julgamento livre: `inconclusivo` se o gate ou a validação
falharem; `associacao` se as pré-tendências forem rejeitadas, o sinal mudar na robustez ou DR e PSM
discordarem; `causal_candidata` só quando tudo passa.

## Princípios

- **Só dados públicos ou sintéticos.**
- **Ficha congelada.** Tratamento, comparação, janela e resultado ficam escritos antes de estimar. Mudar qualquer um deles gera uma nova versão da ficha, com nova baseline.
- **A recorrência nunca muda a especificação.** A execução trimestral usa sempre a mesma ficha.
- **Validar antes de concluir.** Se o pipeline não recupera um efeito plantado, o resultado real sai `inconclusivo`.
- **Fato, hipótese, recomendação e decisão pendente** aparecem separados em cada etapa do log.
- **Todo número mostrado vem do log da execução**, nunca digitado.

## O que tem no repositório

```
harness-lab/
├── docs/              Knowledge Base: caso, arquitetura, log de decisões, fichas congeladas
│   ├── fichas/        agencias_credito_v1.yaml · agencias_credito_v2.yaml
│   └── decisoes_negocio.yaml   decisões tomadas com base nos estudos (premissa + limiar)
├── skills/            procedimentos metodológicos (triagem causal)
├── tools/             código executável e testável
│   ├── estban.py               download, leitura, não-reporte, município-mês, fechamentos
│   ├── causal_panel.py         base causal (mensal ou trimestral, covariáveis pré)
│   ├── validate_causal_panel.py  gate de contrato, uma regra por função
│   ├── estimate.py             Callaway & Sant'Anna, event study, teste calibrado, janela recente
│   ├── matching.py             PSM por coorte, gate de balanceamento, event study empilhado
│   ├── simulate.py             validação semi-sintética (efeito e pré-tendência plantados)
│   ├── report.py · build_dashboard.py   relatório em linguagem de negócio e painel HTML
│   └── triage_eval.py · decisoes.py     avaliação da triagem e registro de decisões
├── data_products/     contratos: causal_panel.yaml, decisoes_negocio.schema.yaml
├── workflows/         orquestrador, etapas do caso, recorrência e baseline
├── evals/             perguntas, gabarito e respostas da triagem
├── notebooks/         exploração do Historiador
├── scripts/           rodar_recorrente.bat (agendador do Windows)
├── tests/             testes das tools e do workflow (sem rede)
├── runs/              historico_efeitos.csv e estado.json (versionados); execuções ficam locais
└── painel.html        última execução: versões, nível, event study, histórico
```

## Como rodar

O projeto Python fica na raiz (`pyproject.toml`, gerenciado com [uv](https://docs.astral.sh/uv/)); os
comandos rodam de dentro da pasta `harness-lab/`.

```bash
uv sync
cd harness-lab

# testes (sem rede)
uv run pytest

# pipeline completo com dado real: baixa a ESTBAN, estima e gera relatório e painel
uv run python -m workflows.runner --modo real --inicio 2019-01 --fim ultimo --uf PE

# checagem recorrente: só roda se o BCB publicou ou revisou dados (código 10 = sem dado novo)
uv run python -m workflows.runner --modo recorrente --uf PE

# regenerar o painel a partir de um log
uv run python -m tools.build_dashboard runs/<run_id>/log.jsonl

# avaliar a triagem contra o gabarito
uv run python -m tools.triage_eval
```

A única rede usada é `www.bcb.gov.br`. Cada execução grava `runs/<run_id>/` com `log.jsonl`,
`relatorio.md`, `event_study.png` e, na ficha v2, `balanceamento.csv` e `balanceamento.png`.
O `painel.html` abre com dois cliques e não depende de servidor.

## Versionamento

| Versão | Exemplo | Muda quando |
| --- | --- | --- |
| Dados | `ultimo_mes_dados` + `hash_dados` | O BCB publica ou revisa arquivos |
| Ficha | `agencias_credito_v2` | Muda tratamento, janela, comparação ou resultado (nova baseline) |
| Pipeline | `impacto_agencias@2.0.0` | Muda o código (MAJOR = muda o método) |
| Contrato | `causal_panel 2.0.0` | Muda o formato da base causal |
| Execução | `run_id` | Toda execução; liga todas as versões numa linha do histórico |

O `painel.html` é uma vista, sobrescrita a cada execução. O registro fica em `runs/<run_id>/`, em
`runs/historico_efeitos.csv` (só acrescenta linhas) e numa tag `run-<run_id>` por execução.

## Estado atual

| Ficha | O que mudou | Resultado |
| --- | --- | --- |
| `agencias_credito_v1` | Perder ≥ 1 agência, coortes mensais, CS sem covariáveis | 🟡 Associação: pré-tendências rejeitadas; tamanho do efeito dominado por municípios que ficaram sem agência (zero por construção) |
| `agencias_credito_v2` | Exclui municípios que ficam sem agência, coortes trimestrais, CS duplamente robusto, PSM por coorte, teste calibrado por placebo, validação em 20 sementes | ⚪ Inconclusivo: a validação semi-sintética não atingiu 80% das sementes; o PSM não balanceou; sem baseline, o monitor fica em modo cinza |

Os detalhes, números e motivos de cada execução estão no `painel.html`, nos relatórios gerados e no
log de decisões (`docs/decisoes.md`). Um resultado `inconclusivo` bem explicado é um resultado
válido: o laboratório existe para mostrar **quando os dados não sustentam uma conclusão**.

## Achados no caminho

- O BCB publicou o arquivo de **jul/2023 sem nenhuma linha**; o pipeline detecta e registra, sem tratar como fechamento.
- **Não-reporte** de instituições aparece como "colapso" do crédito; é marcado e nunca vira fechamento.
- No pacote `differences` 0.3.0, `ATTgt.wald_pre_test` está quebrado; o teste conjunto foi reimplementado a partir das funções de influência e conferido contra os erros-padrão do próprio pacote.
- O Wald assintótico rejeitava pré-tendências demais em placebo; a v2 calibra o p-valor por permutação.

## Próximos passos

- Monitor de lift com regras de alerta (queda de lift, nível que cai, evidência fraca, dado, premissa violada, saúde do pipeline, grupo comparável).
- Simulação de cenários para demonstração (estável, queda, dado ruim, evidência fraca), sempre separada dos dados reais.
- Seção "Decisões monitoradas" no topo do painel.

---

<p align="center"><sub>Dados: ESTBAN — Estatística Bancária Mensal por Município, Banco Central do Brasil (dados públicos).<br>Projeto pessoal de estudo · Licença MIT (veja <a href="LICENSE">LICENSE</a>).</sub></p>
