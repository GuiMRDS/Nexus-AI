# ADR 0002 — Busca híbrida fica atrás da flag

- **Status:** aceita (2026-12-16)
- **Evidência:** [`busca_hibrida_2026-12-16_b6ed1b1`](../resultados/experimentos/busca_hibrida_2026-12-16_b6ed1b1.md)

## Contexto

A busca vetorial perde termos exatos e raros: o contato de Produto (`fat-10`) nem chegava aos
20 candidatos. A fase 2 pediu uma busca híbrida (BM25 + vetorial, fundidas por Reciprocal Rank
Fusion) com uma regra prévia: só vira padrão se melhorar o recall@5 sem piorar a latência p95
da recuperação em mais de 20%.

## Decisão

Implementar a busca híbrida (`processing/lexical.py`, `Retriever(busca_hibrida=True)`) e
mantê-la **desligada**, ligável por `NEXUS_BUSCA_HIBRIDA`.

Medição com 99 casos, mesmo índice e mesmo reranker:

| Busca | recall@5 | recall@20 | MRR | nDCG@5 | p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vetorial | 95,4% | 96,9% | 0,855 | 0,838 | 2216 |
| Híbrida | 95,4% | 98,5% | 0,870 | 0,853 | 2222 |

O recall@5 não mudou: o `fat-10` entrou no top 5 e o `calc-07` saiu. A latência ficou igual
(BM25 + RRF custam 1,5 ms no p95). Pela regra combinada, a híbrida não vira padrão.

## Alternativas

- **Ligar mesmo assim**, porque MRR, nDCG@5 e recall@20 melhoraram: rejeitada para não mudar
  a regra depois de ver o resultado.
- **`rank-bm25`:** rejeitada; o BM25 cabe em 40 linhas sem dependência nova e fica explicado
  em `docs/ml.md`.
- **Reaproveitar `agents/document_search.py`:** a ideia (normalização sem acento e stopwords em
  português) foi reaproveitada, mas aquele código pontua por contagem de termos, sem IDF nem
  normalização pelo tamanho, e lê os arquivos do disco a cada busca.

## Consequências

- O código fica pronto e testado; ligar é só configurar `NEXUS_BUSCA_HIBRIDA=1`.
- O recall@20 maior beneficia o reranker ajustado (ADR 0004), que reordena os candidatos:
  vale medir de novo a híbrida junto com ele.
- O índice BM25 fica em memória e é refeito quando os IDs da coleção mudam (reindexação).
