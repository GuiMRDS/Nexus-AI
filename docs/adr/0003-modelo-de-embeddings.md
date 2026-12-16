# ADR 0003 — O MiniLM continua como modelo de embeddings

- **Status:** aceita (2026-12-16)
- **Evidência:** [`embeddings_2026-12-16_5a50eb2`](../resultados/experimentos/embeddings_2026-12-16_5a50eb2.md) (chunk 1000) e [`embeddings_chunk500_2026-12-16_dee379f`](../resultados/experimentos/embeddings_chunk500_2026-12-16_dee379f.md) (chunk 500)

## Contexto

O índice usa `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensões, 128 tokens). Com chunks de
1000 caracteres, 7,8% dos trechos passam de 128 tokens e o modelo não lê o final deles. A fase 2
pediu a comparação com dois modelos multilíngues pequenos que rodam em CPU: `multilingual-e5-small`
e `bge-m3`. A regra combinada para trocar: recall@5 final ≥ o atual, MRR ou nDCG@5 maior e p95
até 20% pior; depois, a avaliação completa com a Groq não pode piorar.

## Decisão

Manter o MiniLM. Os dois concorrentes recuperam melhor **antes** do reranker, mas o que chega ao
LLM é a lista **depois** do reranker, e ali nenhum vence:

| Chunk | Modelo | recall@5 vetorial | recall@20 | recall@5 final | MRR | nDCG@5 | Embedding p50 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | MiniLM | 87,7% | 96,9% | 95,4% | 0,855 | 0,838 | 17 ms |
| 1000 | e5-small | 92,3% | 98,5% | 96,9% | 0,851 | 0,836 | 20 ms |
| 1000 | bge-m3 | 93,8% | 98,5% | 92,3% | 0,842 | 0,813 | 170 ms |
| 500 | MiniLM | 92,3% | 98,5% | 96,9% | 0,861 | 0,802 | 19 ms |
| 500 | e5-small | 92,3% | 98,5% | 95,4% | 0,843 | 0,789 | 21 ms |

Com chunk 1000, o e5-small ganha 1 caso no recall@5 final, mas MRR e nDCG@5 caem um pouco: falha
na segunda condição. Com chunk 500, que é o candidato da ablação (ADR 0001), o e5-small perde no
recall@5. O bge-m3 é 10 vezes mais lento por consulta e piora o resultado final.

## Alternativas

- **e5-small com chunk 1000:** rejeitado pela regra (MRR e nDCG@5 menores), e o chunk 1000 deve
  ser trocado.
- **bge-m3:** rejeitado (recall@5 final menor, 1024 dimensões, 170 ms por consulta em CPU).
- **Medir só a busca vetorial:** levaria a escolher o bge-m3. O reranker reordena os 20
  candidatos; ganhar no recall@20 só ajuda se o caso estava fora dos 20.

## Consequências

- Nenhuma reindexação nem download novo em produção.
- A truncagem em 128 tokens continua; com chunk 500 ela cai para 5,6% dos trechos.
- A linha "consulta e5 × índice MiniLM" (recall@5 vetorial de 49,2%) fica como prova de que o
  modelo da consulta e o do índice precisam ser o mesmo (explicação em `docs/ml.md`).
- O `EmbeddingService` já aplica os prefixos `query: `/`passage: ` do e5, para uma troca futura.
