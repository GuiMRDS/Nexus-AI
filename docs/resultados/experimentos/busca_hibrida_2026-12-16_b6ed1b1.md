# Busca híbrida: vetorial + BM25 com Reciprocal Rank Fusion

Gerado por `scripts/experimentos/busca_hibrida.py` em 2026-12-16T14:47:48-03:00, commit `b6ed1b1`, conjunto `perguntas.jsonl` (99 casos, sha256 `8153cb9753c9`). Dados completos no JSON de mesmo nome.

Mesmo índice, mesmo reranker, limiar -3,5. Latência = recuperação inteira por consulta (embedding, busca, BM25 + fusão e reranqueamento).

| Busca | recall@5 | recall@20 | MRR | nDCG@5 | p50 (ms) | p95 (ms) | BM25 + RRF p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Vetorial | 95,4% | 96,9% | 0,855 | 0,838 | 1112 | 2216 | — |
| Híbrida | 95,4% | 98,5% | 0,870 | 0,853 | 1147 | 2222 | 1,5 |

**Decisão:** recall@5 não melhorou; p95 variou 0,3% (tolerância 20,0%). A busca híbrida fica desligada (atrás da flag).

## Casos em que a fonte esperada entrou ou saiu do top 5

- `fat-10` Com quem falo sobre sugestões de melhoria do produto? — entrou com a híbrida
- `calc-07` Uma equipe com 50 pessoas cabe em qual plano? — saiu com a híbrida
