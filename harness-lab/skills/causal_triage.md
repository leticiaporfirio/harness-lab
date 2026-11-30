# Skill: causal_triage — é pergunta causal? Quem lidera?

## Objetivo

Receber um pedido do negócio e devolver, sem jargão, **o tipo de resposta, quem responde e o que
falta**. Evita gastar um estudo causal (semanas) com pergunta que é de histórico, previsão,
segmentação ou mercado, ou que não muda nenhuma decisão.

## Pré-condições

- Pedido com: pergunta, decisão que muda com a resposta, prazo. Se faltar a decisão, a triagem
  ainda roda: a pergunta 3 trata disso.
- Acesso à biblioteca de respostas: `runs/historico_efeitos.csv` e `docs/fichas/` (estudos já feitos
  ou em andamento).

## Entradas

`pergunta` (texto), `decisao` (opcional), `prazo` (opcional), fontes de dados disponíveis
(hoje: ESTBAN por agência e por município, BCB).

## Etapas

0. **Biblioteca.** A mesma pergunta (mesmo tratamento, resultado e população) já tem resposta
   registrada em `runs/historico_efeitos.csv` ou ficha congelada com resultado? Se sim →
   `biblioteca`. Uma ficha só em elaboração não conta.
1. **Q1 — É efeito de uma ação?** A pergunta pede a diferença que uma ação/evento (tratamento)
   causa num resultado, comparada com não ter acontecido? Perguntas de "quanto/onde/quando"
   (histórico), "quem vai" (previsão), "quais se parecem / andam juntos" (segmentação/associação)
   e "por que concorrentes fazem X" (mercado) → **não** → `outro_agente`.
2. **Q2 — Está bem definida?** Tratamento, unidade, resultado, população e horizonte podem ser
   escritos sem ambiguidade? Se não → `reformular`, com `perguntas_faltantes`.
3. **Q3 — Alguma decisão muda com a resposta?** Existe decisão identificável (de quem pede ou de
   uma persona explícita) cujo rumo depende do resultado? Se não → `recusar`.
4. **Q4 — Há comparação nos dados?** Existem unidades não tratadas (ou ainda não tratadas)
   comparáveis, com dado antes e depois, na fonte disponível? Tratamento simultâneo para todos ou
   resultado sem fonte → **não** → `descritiva_com_ressalva`.
5. Passou nas 4 → `estudo_causal`: abrir ficha (`docs/fichas/`), Investigador lidera.

Pare na primeira pergunta respondida com "não". As seguintes ficam `nao_avaliada`.

## Caminhos

| caminho | quando | mensagem típica |
| --- | --- | --- |
| `biblioteca` | já respondida | "Já respondemos isso em [data]. Resultado e grau de confiança." |
| `outro_agente` | Q1 = não | "Isto é uma pergunta de histórico/previsão/segmentação/mercado. Vai para [agente]." |
| `reformular` | Q2 = não | "Para responder, precisamos saber: [lista]." |
| `recusar` | Q3 = não | "Nenhuma decisão muda com a resposta. Se houver uma, reabra o pedido." |
| `descritiva_com_ressalva` | Q4 = não | "Mostramos o que aconteceu, mas os dados não permitem dizer que foi por causa da ação." |
| `estudo_causal` | passou nas 4 | "Vamos medir o efeito e acompanhar a cada nova publicação dos dados." |

## Agente líder

| agente | responde | sinais na pergunta |
| --- | --- | --- |
| `historiador` | o que aconteceu, quanto, onde, quando | contagens, rankings, séries, "já tinham", "quantos" |
| `investigador` | efeito de uma ação (causal) | "reduz", "aumenta", "efeito de", "por causa de" sobre ação nossa ou do mercado |
| `futurista` | o que vai acontecer | "risco de", "vai", "próximo", previsão por unidade |
| `conector` | relações e segmentos | "têm mais", "se parecem", correlação entre características |
| `concorrencia` | comportamento de outras instituições e do mercado | "por que os bancos", estratégia de concorrentes |

Regras: `outro_agente` → líder é o agente do tipo de pergunta. `reformular`, `recusar` e
`estudo_causal` sobre efeito de ação → `investigador`. `descritiva_com_ressalva` → `historiador`
(mostra o que aconteceu), com `investigador` de apoio para escrever a ressalva.

## Saída obrigatória

```yaml
pergunta: "..."
respostas: {q1_efeito_de_acao: sim, q2_bem_definida: sim, q3_decisao_muda: sim, q4_ha_comparacao: sim}
caminho: estudo_causal
agente_lider: investigador
agentes_apoio: [historiador, conector]
motivo: "uma frase"
mensagem_ao_solicitante: "em linguagem de negócio, sem jargão"
perguntas_faltantes: []
```

Valores de `respostas`: `sim`, `nao`, `nao_avaliada`.

## Validações

- `caminho` é coerente com a primeira resposta `nao` (ou `estudo_causal` se não houver).
- `mensagem_ao_solicitante` sem siglas de método (DiD, ATT, event study, IC).
- `perguntas_faltantes` não vazia se e só se `caminho = reformular`.

## Limitações

- A biblioteca hoje só tem o estudo de agências → crédito; a triagem não procura respostas em
  outras bases.
- Q3 depende de a decisão estar escrita. Pedido sem decisão explícita pode ser aceito se houver
  persona registrada na ficha (como no caso de agências); isso é registrado no `motivo`.

## Quando parar

Na primeira resposta "não". Triagem nunca inicia estimação: só abre a ficha.
