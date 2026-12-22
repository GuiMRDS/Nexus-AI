# Changelog

Mudanças relevantes por fase. Números vêm dos relatórios em `docs/resultados/`.

## Fase 1 — Custo e avaliação (2026-12-15)

### Custo (PR #1)

- Tokens de entrada e saída de cada chamada ao LLM (inclusive a nova tentativa) e
  diagnóstico por etapa (`Diagnostico`), gravados no monitoramento com `custo_usd`.
- Preço por modelo (`PRECOS_GROQ_USD_MTOK`, `NEXUS_PRECO_ENTRADA_USD_MTOK`,
  `NEXUS_PRECO_SAIDA_USD_MTOK`) e bloco `custo` em `/api/v1/metricas`.
- Orçamento diário (`NEXUS_ORCAMENTO_DIARIO_USD`): atingido o teto, a API responde o
  fallback sem chamar o LLM.

- Painel de qualidade com a seção "Custo do LLM": custo total, custo médio por consulta e
  por resposta dada, tokens médios de entrada e saída e economia estimada dos fallbacks.

### Avaliação

- Conjunto de avaliação de 15 para 99 casos em 7 categorias, com `fontes_esperadas`,
  `proibido` e `id`.
- `scripts/avaliar.py`: métricas separadas de recuperação (recall@5, recall@20, MRR,
  nDCG@5, curva do limiar), geração, alucinação (com LLM-juiz opcional e prompt
  versionado) e operação (latência p50/p95 por etapa, tokens, custo). Relatórios em
  `docs/resultados/` com data, commit, modelo e configuração.
- A avaliação com o LLM roda só localmente; a chave da Groq não vai para o CI. Ao bater
  no limite de requisições, o script para e `--retomar` roda só os casos que faltaram.
- Linha de base da recuperação: recall@5 95,4%, recall@20 96,9%, MRR 0,853, nDCG@5 0,799.

### Agente

- Saída estruturada em modo strict (`ProviderStrategy(RespostaGerada, strict=True)`): o
  `gpt-oss-120b` devolvia o próprio JSON Schema em 3 de 64 casos da primeira rodada, o
  que virava 502. Uma saída fora do formato agora conta como falha da 1ª tentativa e,
  se repetir, vira fallback (`saida_invalida`).

### Índice

- `data/documents/.nexusignore`: o PDF do FAQ, o inventário e o plano de coleta saem do
  índice (dívidas 3 e 5). nDCG@5 0,799 → 0,838; top 5 com documento duplicado
  24,2% → 0%; recall inalterado.
- A curadoria não aponta como "sem inventário" os arquivos do `.nexusignore`.
- `NEXUS_MIN_RELEVANCE` recalibrado com 99 casos e mantido em `-3.5` (joelho da curva).

### Linha de base da geração (2026-12-16)

- Primeira avaliação completa com o `openai/gpt-oss-120b` (`docs/resultados/2026-12-16_2832fbd.md`):
  cobertura 85,9%, conteúdo 75,0%, recusa correta 94,1%, 2 falsos positivos em 34,
  0 respostas com conteúdo proibido e 0 erros; rejeição na 1ª tentativa 5,1%; latência p50
  8.107 ms; US$ 0,000440 por consulta.
- Pontos fracos medidos: cálculo (cobertura 37,5%, dívida 2) e a tabela de contatos
  (dívida 13). A saída em modo strict eliminou os 502 da rodada parcial.

## Fase 2 — Fundamentos de ML (2026-12-16 a 2026-12-17)

Experimentos em `scripts/experimentos/`, relatórios em `docs/resultados/experimentos/`,
explicações em `docs/ml.md` e decisões em `docs/adr/`.

- **Ablação** (chunk 500/1000/1500 × top-k 3/5/8 × com e sem reranker): sem o reranker o
  recall@5 cai 7 a 8 pontos e os tokens de contexto sobem cerca de 50%. Chunk 500 com k = 5:
  recall@5 96,9% contra 95,4%, 350 tokens de contexto contra 359 e p95 da recuperação de
  1465 ms contra 2255 ms. Na avaliação completa com a Groq, porém, a cobertura caiu de
  85,9% para 84,8% (`calc-02` e `calc-03` perdidos, `adv-01` ganho), e a troca foi desfeita:
  o chunk continua com 1000 (ADR 0001).
- **Embeddings:** `multilingual-e5-small` e `bge-m3` recuperam mais antes do reranker, mas
  nenhum vence o MiniLM depois dele; o MiniLM fica (ADR 0003). Consultar um índice MiniLM
  com o e5 derruba o recall@5 vetorial para 49,2%: o modelo precisa ser o mesmo dos dois lados.
- **Busca híbrida** (BM25 + vetorial com Reciprocal Rank Fusion) atrás de
  `NEXUS_BUSCA_HIBRIDA`: recall@20 96,9% → 98,5% e MRR 0,855 → 0,870, mas recall@5
  empatado em 95,4%; pela regra combinada, fica desligada (ADR 0002).
- **Reranker ajustado** com 124 perguntas sintéticas (geradas pelo `qwen3.8-27b`, 29
  descartadas por semelhança com a avaliação), divisão por trecho e treino em CPU: ganhou no
  conjunto oficial, mas o MRR no teste sintético caiu de 0,905 para 0,863; rejeitado por
  overfitting (ADR 0004).
- `EmbeddingService` aplica os prefixos `query: `/`passage: ` dos modelos e5; o chunking aceita
  até 2000 caracteres.

## Fase 3 — Agente com ferramentas e observabilidade (2026-12-16 a 2026-12-21)

- Agente com ferramentas atrás de `NEXUS_AGENTE_FERRAMENTAS`: `buscar_documentos` (filtro
  por área), `calcular` (aritmética com `ast`, sem `eval`), `consultar_contato` e
  `responder`. A recuperação inicial e o limiar são os mesmos da cadeia.
- Resultados da calculadora entram na validação como números derivados, só quando todos os
  operandos têm respaldo nos trechos (dívida 2), sem afrouxar a regra para o resto.
- Controle do laço: máximo de passos, timeout por chamada e total, orçamento de tokens,
  backoff exponencial (respeitando o `retry-after` da Groq) para 429/5xx/timeout, e chamada
  de ferramenta inválida tratada como falha de formato.
- Tracing: um span por estágio (recuperação, embedding, busca, rerank, cada chamada ao LLM,
  cada ferramenta, validação) com tokens, custo, scores e tentativas; `trace_id` na resposta
  e no SQLite; página `/trace` no painel; exportação opcional para OpenTelemetry (extra
  `observabilidade`, `NEXUS_OTEL_EXPORTADOR`).
- Logs JSON com `trace_id` e `interacao_id`, sem a pergunta e com máscara para a chave da
  Groq, OCIDs, e-mails, CPFs e cartões (`NEXUS_LOGS_JSON`).
- Avaliação completa com o agente (`docs/resultados/2026-12-21_f6b43aa.md`): cobertura 88,9%
  contra 85,9%, cálculo 62,5% contra 37,5%, 2 falsos positivos, 0 respostas com conteúdo
  proibido e fallback por validação 0%; custo por consulta US$ 0,000645 contra US$ 0,000440.
  Como o custo subiu, a cadeia continua padrão e o agente fica atrás da flag (ADR 0008).

## Fase 4 — Visibilidade e documentação (2026-12-17 a 2026-12-21) — v0.5.0

- Logo, seções "Resultados" (recall@5, cobertura, alucinação, p95, custo) e "Evolução"
  (v0.2 a v0.5) no README, com números dos relatórios.
- ADRs 0005 a 0007: reranker em dois estágios, validação determinística e limiar calibrado.
- Versão única em `nexus_ai.__version__` (pyproject dinâmico e FastAPI), resolvendo a dívida
  8; releases marcadas com as tags v0.2.0 a v0.5.0.
- README sem frases que sugiram produção: o deploy está preparado, mas nunca foi executado.
- Rascunho de artigo em `docs/artigo-rascunho.md`.

## v0.6.2 — Telas no README (2026-12-22)

- README ganha a seção Telas, com capturas reais do chat (resposta com conta, fallback fora do
  escopo, tela inicial) e do painel de trace, e a curva do limiar na seção Avaliação.
- `/health` devolve a versão (`nexus_ai.__version__`), e a barra lateral do chat passa a
  mostrá-la no lugar do "v0.2" fixo.
- Atributos numéricos dos spans guardam 6 casas decimais (antes 4, o que gravava o custo de uma
  consulta, US$ 0,000817, como 0,0008), e o painel de trace mostra `custo_*` em dólar.

## v0.6.1 — Constantes de conta aceita no texto (2026-12-22)

- As constantes 1, 12 e 100 usadas como operando de uma conta aceita passam a valer também no
  texto da resposta ("12 meses"); soltas, sem conta, continuam sem respaldo.
- Avaliação completa (`docs/resultados/2026-12-22_48058ca.md`): cobertura 87,9% → 89,9%,
  cálculo 62,5% → 75,0% (`calc-02` recuperado), conteúdo 78,1% → 84,4%, 1 falso positivo,
  0 conteúdo proibido, fallback por validação 1,3% → 0%; custo US$ 0,000463 → US$ 0,000462.

## v0.6.0 — Calculadora na cadeia padrão (2026-12-21)

- A saída estruturada ganha `calculos`, com a expressão de cada valor calculado; o código refaz
  as contas com a calculadora do agente, e o resultado só é aceito se os operandos estiverem nos
  trechos citados, na pergunta ou nas constantes 1, 12 e 100 (dívida 2).
- Avaliação completa (`docs/resultados/2026-12-21_db7aacd.md`): cobertura 85,9% → 87,9%,
  cálculo 37,5% → 62,5%, falsos positivos 2 → 1, 0 conteúdo proibido, fallback por validação
  3,8% → 1,3%; custo por consulta US$ 0,000440 → US$ 0,000463 (+5,2%). Ligada por padrão
  (`NEXUS_CALCULADORA_CADEIA`, `0` desliga; ADR 0009).
- README atualizado com todo o serviço: funcionalidades, diagrama, tecnologias, estrutura,
  rotinas, exemplo de resposta com `trace_id`, testes e limitações.
