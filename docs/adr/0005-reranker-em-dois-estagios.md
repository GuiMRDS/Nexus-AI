# ADR 0005 — Recuperação em dois estágios: busca vetorial e cross-encoder

- **Status:** aceita (decisão anterior ao roteiro; registrada em 2026-12-16 com a evidência da fase 2)
- **Evidência:** [`ablacao_2026-12-16_b6ed1b1`](../resultados/experimentos/ablacao_2026-12-16_b6ed1b1.md)

## Contexto

O modelo de embeddings codifica pergunta e trecho separadamente: é barato (um vetor por
trecho, calculado na indexação), mas mede só a semelhança geral. Perguntas como "quanto custa o
Pro por ano?" e "quanto custa o Empresarial?" ficam próximas de qualquer trecho de preço.

## Decisão

Recuperar em dois estágios: a busca vetorial traz 20 candidatos, e um cross-encoder
(`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`) lê cada par pergunta + trecho junto e os
reordena; os 5 primeiros acima do limiar (ADR 0007) viram contexto. O score do cross-encoder é
também o que decide se o LLM é chamado.

Na ablação (99 casos, chunk 500, k = 5):

| Recuperação | recall@5 | nDCG@5 | Consultas que chamam o LLM | Tokens de contexto | p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Só vetorial | 92,3% | 0,594 | 99 | 536 | 38 ms |
| Vetorial + cross-encoder | 96,9% | 0,802 | 79 | 350 | 1465 ms |

## Alternativas

- **Só busca vetorial:** 4,6 pontos a menos de recall@5, ordem pior e nenhum score calibrável
  para o limiar; todas as consultas iriam ao LLM, inclusive as fora de escopo.
- **Reranqueamento pelo LLM:** custaria uma chamada a mais por consulta e tiraria a
  determinística da decisão de chamar o LLM.
- **Cross-encoder em todos os trechos:** inviável à medida que a base cresce; 20 candidatos
  cobrem 98,5% dos casos (recall@20).

## Consequências

- A recuperação passa de dezenas de milissegundos para cerca de 1,5 s no p95 em CPU, o maior
  custo de latência antes do LLM.
- O modelo fica em memória (um único worker na API).
- O limiar trabalha na escala de logits do cross-encoder; trocar o modelo exige recalibrar
  (como mostrou o ADR 0004).
