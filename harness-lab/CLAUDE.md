# harness-lab

Laboratório pessoal para prototipar uma arquitetura de análises causais assistidas por agente
(Knowledge Base, Skills, Tools, Data Products, Workflow, Agente). Ver `docs/arquitetura.md`.

Caso de estudo atual: **efeito do fechamento de agências bancárias sobre crédito e depósitos
nos municípios brasileiros**, com dados públicos do Banco Central (ESTBAN). Ver `docs/caso_agencias.md`.

## Regras (não negociáveis)

- Somente dados **públicos** ou **sintéticos**. Nenhum dado, nome ou número de pessoa ou organização real além da fonte pública.
- Não declarar causalidade sem diagnóstico de identificação (tendências pré, balanceamento, robustez).
  Se as condições não forem atendidas, dizer isso explicitamente e parar.
- Não escolher método por sofisticação. Justificar a escolha pelo desenho do tratamento e dos dados.
- Separar sempre: **fato** (verificado nos dados/código), **hipótese**, **recomendação**, **decisão pendente**.
- Não inventar nomes de colunas, códigos de verbete ou regras da fonte: verificar no arquivo ou no dicionário.
- Antes de decisões metodológicas novas, consultar `docs/decisoes.md`. Decisão nova → propor linha nova lá.

## Ambiente

- Python gerenciado por `uv`. Rodar tudo com `uv run ...`. Adicionar pacote: `uv add <pacote>`.
- Testes: `uv run pytest`. Lint/format: `uv run ruff check .` e `uv run ruff format .`
- Windows (terminal MSYS2/bash). Caminhos relativos à raiz do projeto.
- Dados brutos baixados vão em `data/raw/` (fora do Git). Dados processados em `data/processed/` (fora do Git).

## Estrutura

```
docs/            Knowledge Base: arquitetura, caso, decisões
skills/          Procedimentos metodológicos (markdown): objetivo, pré-condições, etapas, critérios, saídas
tools/           Código executável (funções Python puras, testáveis)
data_products/   Definição e contratos dos produtos de dados (schema, granularidade, chaves, qualidade)
workflows/       Orquestração das etapas
simulator/       Geração da versão semi-sintética (efeito plantado)
tests/           Testes das Tools
notebooks/       Exploração (não é fonte de verdade)
data/            raw/ e processed/ — ignorados pelo Git
```

## Convenções de código

- Toda Tool: função com tipos, docstring, sem efeitos colaterais escondidos, com teste em `tests/`.
- Tools não leem tabelas físicas diretamente no meio da análise: consomem um Data Product.
- Funções de estimação recebem e devolvem objetos explícitos (DataFrame + dicionário de metadados/diagnósticos).
- Seeds fixas em qualquer etapa aleatória.

## Modo de trabalho

- Tarefas com mais de 2–3 arquivos: apresentar plano antes de editar.
- Commits pequenos, com mensagem descrevendo o que mudou.
