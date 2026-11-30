# Log de decisões

Formato: data | decisão | motivo | status (vigente / revogada / pendente)

## Vigentes

- 2026-11-29 | O lab usa somente dados públicos ou sintéticos | reprodutibilidade e publicação sem restrição | vigente
- 2026-11-29 | Stack: Python via uv, Git, VS Code, Claude Code em modo Manual (Plan para tarefas grandes) | reprodutibilidade e controle das ações do agente | vigente
- 2026-11-29 | Caso de estudo: efeito do fechamento de agências sobre crédito e depósitos municipais (ESTBAN) | dados públicos com adoção escalonada, seleção não aleatória e problemas reais de qualidade | vigente
- 2026-11-29 | Trabalhar em duas camadas: dados reais e semi-sintéticos com efeito plantado | dados reais não têm efeito verdadeiro conhecido; o sintético permite validar o workflow | vigente
- 2026-11-29 | Método não fixado a priori; escolher pelo desenho do tratamento e pelos diagnósticos | evitar escolher método por sofisticação | vigente
- 2026-11-29 | Unidade de análise: município-mês | granularidade pública disponível | vigente
- 2026-11-29 | Ficha `docs/fichas/agencias_credito_v1.yaml` congelada com decisões padrão (não aprovadas por humano): T2 (perder ≥1 agência, primeiro fechamento a partir de jan/2021), elegíveis = ≥1 agência em jan/2019, tempo zero = primeiro mês sem a agência, comparação not-yet-treated, resultado log(1+crédito), secundários log(1+dep. à vista) e log(1+poupança), janela −24/+24, pré mínimo 12 meses, ATT Callaway & Sant'Anna agregado, parada por pré-tendência conjunta p<0,05 → associação, só o primeiro fechamento, manter zero por construção | permitir a execução contínua do brief; resolve provisoriamente as pendências de tratamento, reabertura, comparação, escopo (PE, 2019-01 em diante) e transformação | **vigente, revisar**
- 2026-11-29 | Estimador: Callaway & Sant'Anna via `differences` 0.3.0 (`ATTgt`, `control_group="not_yet_treated"`, `base_period="universal"`, `est_method="reg"`, sem covariáveis) | tratamento escalonado e absorvente com efeitos possivelmente heterogêneos por coorte, onde TWFE comum é enviesado; `differences` oferece o que a ficha pede | vigente, revisar
- 2026-11-29 | ATT agregado = média dos coeficientes do event study de e = 0 a e = 24, com erro-padrão pela média das funções de influência por município | respeita a janela da ficha (+24 meses); a agregação "simple" do pacote usaria todos os pós-períodos | vigente, revisar
- 2026-11-29 | Teste conjunto de pré-tendências: Wald nos coeficientes e = −24..−2 com correção de Hotelling (F com q e n−q g.l.), calculado com as funções de influência do event study | `ATTgt.wald_pre_test` está quebrado na versão instalada (chama `results(sample_name=...)`, que não existe); com 23 restrições e ~100 municípios, o qui-quadrado assintótico rejeita demais | vigente, revisar
- 2026-11-29 | Robustez "janela de 12 meses" reagrega o mesmo ajuste em −12..+12; "sem capitais" reajusta sem a capital da UF (identificada pelo nome do município) | com base universal, os ATT(g,t) não dependem da janela | vigente, revisar
- 2026-11-29 | Validação semi-sintética: só municípios elegíveis sem nenhum fechamento e que nunca ficaram sem agência; fração tratada = fração real; datas sorteadas das datas reais de primeiro fechamento; seed 20261129; tendência pré do cenário B = queda de 0,5% ao mês no crédito antes do tempo zero | placebo com a mesma estrutura do dado real e efeito conhecido | vigente, revisar
- 2026-11-29 | Contrato `runs/historico_efeitos.csv`: campos do brief (run_id, executado_em, ultimo_mes_dados, hash_dados, ficha_versao, pipeline_versao, contract_version, git_commit, efeito, ic_inf, ic_sup, nivel, n_tratados, n_coortes, status_carta) **mais `motivo`** (primeira_execucao, novo_dado, dado_revisado, republicado_sem_mudanca, execucao_manual) | o brief pede registrar `motivo = dado_revisado` no histórico | vigente
- 2026-11-29 | O modo `real` também acrescenta linha no histórico e atualiza `runs/estado.json` | o histórico guarda toda execução com resultado; o modo recorrente compara com a última execução, manual ou agendada | vigente, revisar
- 2026-11-29 | "Gate de dados" da carta de controle = gate de contrato da base causal. Reprovado → `status_carta = dado`. Dado revisado pelo BCB também vira `dado` (não conta como mudança de efeito). Sem baseline (nenhuma execução `causal_candidata` na ficha) → `atencao` | regra operacional da Tarefa 12 | vigente, revisar
- 2026-11-29 | Republicação detectada pela listagem da API (tamanho e data de publicação por arquivo, guardados no estado); os arquivos alterados são apagados do cache e baixados de novo; o `hash_dados` decide se houve revisão de conteúdo | evita baixar todos os meses a cada checagem | vigente
- 2026-11-29 | Modo recorrente sai com código 10 quando não há dado novo (o `.bat` só faz commit com código 0) | contrato com o agendador | vigente
- 2026-11-30 | **Ficha `agencias_credito_v2` congelada e pipeline `impacto_agencias@2.0.0` (MAJOR: muda o método).** Mudanças: T2 com exclusão dos municípios que ficam sem agência (tratados e comparação), coortes e painel trimestrais, DR (`est_method="dr"`) condicionado em covariáveis móveis de 12 meses, teste de pré-tendências calibrado por placebo, validação semi-sintética com 20 sementes (≥ 80%), PSM por coorte. A v1 e seu histórico ficam; a carta de controle da v2 começa do zero | problemas da execução 20261129-204427-9cb8ba (RELATORIO_EXECUCAO §4, §5, §8) | vigente, revisar
- 2026-11-30 | Contrato `causal_panel` 2.0.0 (período pode ser trimestre; `x_*` móveis com `qa_x_ultimo_mes` por linha; flag `qa_excluido_sem_agencia`). A 1.0.0 continua suportada para a ficha v1; o gate compara a versão do painel com a da ficha | validador e base mudam juntos | vigente
- 2026-11-30 | DR usa só `x_log_credito_pre`, `x_tend_credito_pre` e `x_n_instituicoes_pre`; o PSM usa as 6 covariáveis | com as 6, o DR ficou numericamente instável no dado real (erro-padrão de ~2e10 em um coeficiente pré, estatística do teste degenerada) por separação no propensity score em coortes de 1 a 3 municípios | vigente, revisar
- 2026-11-30 | Não usar o resultado defasado mês a mês como covariável; a tendência de 12 meses resume a trajetória | evitar queda fabricada por regressão à média | vigente, revisar
- 2026-11-30 | Covariáveis faltantes no início da série (janela móvel incompleta, 2019) são preenchidas com o valor mais próximo da unidade só na matriz de estimação; o `differences` usa o valor do período base, sempre posterior | o pacote não aceita covariável faltante | vigente, revisar
- 2026-11-30 | PSM por coorte trimestral: logística com covariáveis padronizadas e regularização L2 padrão do scikit-learn (C = 1), para evitar separação em coortes pequenas; covariáveis no trimestre anterior à coorte; suporte comum pelo intervalo do score dos controles; 1:2 com reposição, caliper de 0,2 desvio-padrão do logit; peso do controle = soma de 1/(nº de vizinhos do tratado); estimação empilhada com EF município×coorte e período×coorte, erros agrupados por município | desenho do brief M2b; regularização registrada como escolha própria | vigente, revisar
- 2026-11-30 | SMD de balanceamento empilha as coortes e usa o desvio-padrão de antes do pareamento como referência; tamanho efetivo pela fórmula de Kish sobre os pesos de controle | definição operacional do gate | vigente, revisar
- 2026-11-30 | Ficha ativa do runner (modo real sem `--ficha` e modo recorrente) passa a ser `agencias_credito_v2` | o monitoramento de lift usa a v2; a v1 continua executável com `--ficha docs/fichas/agencias_credito_v1.yaml` | vigente, revisar
- 2026-11-30 | Baseline (`runs/baseline_<ficha>.json`) só é criada se: nível `causal_candidata`, validação ≥ 80% das sementes (A e B), DR e PSM consistentes ou PSM não balanceado; se o PSM balancear no dado real, ele também precisa recuperar o efeito plantado em ≥ 80% das sementes. Uma vez criada, não é sobrescrita | regra da M3 | vigente, revisar
- 2026-11-30 | Na validação da v2, os cenários semi-sintéticos usam como referência do teste calibrado a distribuição de placebos do dado real (mesma execução), em vez de recalibrar em cada semente | 20 sementes × 200 placebos seria inviável; os cenários são construídos com municípios não tratados da mesma base | vigente, revisar
- 2026-11-30 | Calibração do teste (alerta A6) = taxa de rejeição a 5% dos placebos da 2ª metade contra a distribuição da 1ª metade; alvo 2%–10% | medida operacional de estabilidade da referência | vigente, revisar

## Fatos da fonte (verificados nos dados)

- 2026-11-29 | Tarefa 1: ESTBAN por agência, PE, jan/2019 a ago/2026 | 92 arquivos baixados, nenhum mês não publicado; 113 municípios aparecem no painel, 111 com agência em jan/2019 | fato
- 2026-11-29 | O arquivo `202307_ESTBAN_AG.csv.zip` foi publicado pelo BCB **sem nenhuma linha de dados** (só título e cabeçalho; a própria API lista 1.245 bytes) | jul/2023 não existe no painel; fechamentos entre jun/2023 e ago/2023 aparecem em ago/2023 | fato
- 2026-11-29 | Não-reporte detectado: CNPJ 00416968 de jan/2019 a ago/2020 (20 meses) e CNPJ 90400888 de jan/2025 a mar/2025 (3 meses) | fechamento real dentro de uma janela de não-reporte não é detectado por `detect_closures` (limitação) | fato

## Pendentes

- Definição de tratamento: T1 (perde a última agência) vs T2 (perde pelo menos uma)
- Regra para reaberturas
- Grupo de comparação: not-yet-treated vs never-treated
- UF e período do escopo inicial
- Transformação dos outcomes (log, per capita) e tratamento de zeros
- Como identificar e separar realocação contábil de efeito econômico

## Revogadas

(nenhuma)
