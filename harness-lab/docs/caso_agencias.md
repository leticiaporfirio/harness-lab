# Caso: fechamento de agências bancárias

Status: especificação inicial (2026-11-29). Itens marcados **[A verificar]** dependem de inspeção dos dados.

## 1. Pergunta de negócio

O fechamento de agências bancárias reduz o volume de crédito e de depósitos no município?
Perguntas derivadas:
- O efeito é diferente quando o município fica **sem nenhuma agência**?
- O efeito varia por porte do município, região ou tipo de instituição (pública/privada)?
- O efeito é imediato, gradual ou se dissipa com o tempo?

## 2. Fonte

**ESTBAN — Estatística Bancária Mensal por Município** (Banco Central do Brasil).
- Saldos mensais de contas de balanço (plano COSIF) por agência e por município, desde 1988.
- Arquivos CSV públicos no site do BCB (página "Estatística Bancária por Município"), codificação Latin-1.
- O nome dos arquivos e o layout mudaram ao longo dos anos. **[A verificar]** padrão por período.
- Referência de implementação: pacote R `estbanr` (download, leitura, dicionário de verbetes, detecção de não-reporte).

Fontes complementares (públicas), se necessárias:
- População municipal (IBGE) para variáveis per capita.
- Cadastro de agências do BCB (dados abertos) para validar fechamentos.

## 3. Unidade, tempo e tratamento

- **Unidade de análise:** município-mês (agregado a partir do arquivo por agência).
- **Evento:** fechamento de agência, inferido pelo desaparecimento de uma agência do arquivo por agência.
- **Definições candidatas de tratamento** (decisão pendente):
  - T1 — município perde **a última** agência (fica sem agência). Evento mais nítido e raro.
  - T2 — município perde **pelo menos uma** agência. Mais casos, mas tratamento com intensidade variável.
- **Tempo zero:** primeiro mês sem a agência.
- **Tratamento absorvente:** os estimadores escalonados assumem que, uma vez tratado, o município permanece tratado.
  Reaberturas precisam de regra explícita (excluir, ou usar apenas o primeiro fechamento). **[A verificar]** frequência.

## 4. Estimando

- Principal: **ATT** — efeito médio do fechamento sobre os municípios que tiveram fechamento,
  por coorte (mês do fechamento) e por tempo relativo ao evento, depois agregado.
- Grupo de comparação: municípios **ainda não tratados** (not-yet-treated) e/ou **nunca tratados**.
  A escolha muda a hipótese de identificação e deve ser registrada.

## 5. Outcomes

- Operações de crédito (verbete 160).
- Depósitos (à vista, poupança, a prazo). **[A verificar]** códigos dos verbetes no dicionário.
- Transformação: log ou per capita. **[A verificar]** tratamento de zeros (município sem agência tem saldo zero por construção).

## 6. Ameaças à identificação e armadilhas conhecidas

1. **Seleção:** bancos tendem a fechar agências em municípios já em declínio. Tendências paralelas provavelmente
   não valem sem condicionamento. Diagnóstico obrigatório: event study com períodos pré-tratamento.
2. **Realocação contábil (efeito mecânico):** quando a agência fecha, as carteiras podem ser transferidas para
   outra agência em outro município. A queda no município pode ser contábil, não econômica.
   Isso precisa ser separado de uma redução real de crédito. **[A verificar]** como isso aparece nos dados.
3. **Não-reporte:** há meses em que uma instituição aparece com todas as contas zeradas, o que somado parece
   colapso seguido de recuperação. Não pode ser confundido com fechamento.
4. **Fusões e incorporações:** troca de CNPJ ou código de agência sem fechamento físico.
5. **Mudanças de layout** do arquivo ao longo do tempo.
6. **Tendência secular:** digitalização bancária reduz agências e altera o uso de crédito em todo o país.
7. **Saldo zero por construção** em T1: o outcome no município pode ir a zero simplesmente porque não há agência
   para registrar o saldo. Isso afeta a interpretação.

## 7. Abordagem metodológica (não fixada)

Candidatos, a escolher conforme diagnóstico:
- DiD com adoção escalonada: Callaway & Sant'Anna; Sun & Abraham. Usar decomposição de Goodman-Bacon para
  mostrar o problema do TWFE comum.
- Event study para avaliar pré-tendências e dinâmica.
- Condicionamento em covariáveis pré-tratamento (tamanho, tendência prévia de crédito, região) via
  ponderação ou DiD condicional.
- Robustez: janelas diferentes, grupos de comparação diferentes, exclusão de capitais, placebo em datas falsas.

## 8. Duas camadas de dados

1. **Real:** ESTBAN como publicada. Testa robustez a dados sujos e o julgamento do agente.
2. **Semi-sintética:** mesma estrutura e covariáveis reais, com efeito **plantado** de magnitude conhecida
   (e cenários com violação de tendências paralelas plantada). Testa se o workflow recupera o efeito
   e se recusa concluir quando deve.

## 9. Escopo inicial sugerido

- Começar com **uma UF** e um período curto para ter dados pequenos e iteração rápida. **[Decisão pendente]** qual UF e período.
- Primeiro marco: Data Product `dp_estban_municipio_mes` validado, com flags de não-reporte e eventos de fechamento.
