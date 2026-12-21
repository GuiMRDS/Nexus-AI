# Reranker ajustado com perguntas sintéticas

Gerado por `scripts/experimentos/reranker_ajuste.py` em 2026-12-16T15:38:29-03:00, commit `33ed73a`, conjunto `perguntas.jsonl` (99 casos, sha256 `8153cb9753c9`). Dados completos no JSON de mesmo nome.

Base `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`; índice MiniLM com chunks de 500 caracteres (71 trechos). Treino em CPU: 221 s.

## Dados

124 perguntas sintéticas (geradas por `qwen/qwen3.8-27b`, sem ver a avaliação); 0 sem trecho com a resposta e 0 sem negativos ficaram de fora. A divisão é por trecho positivo, estratificada por arquivo: todas as perguntas de um trecho caem no mesmo lado.

| Lado | Pares | Trechos |
| --- | ---: | ---: |
| treino | 95 | 41 |
| validacao | 15 | 8 |
| teste | 14 | 8 |

## Treino

| Época | Perda | MRR validação | Escolhida |
| --- | ---: | ---: | ---: |
| 0 | — (original) | 0,790 |  |
| 1 | 0,5147 | 0,911 | sim |
| 2 | 0,3381 | 0,911 |  |

## Teste sintético (trechos que o modelo nunca viu)

MRR do positivo entre ele e os seus negativos difíceis: original 0,905, ajustado 0,863.

## Conjunto oficial (99 casos)

O limiar do ajustado é recalibrado nos próprios casos oficiais: o maior com a melhor precisão entre os que mantêm o recall do gate do original. Isso usa o conjunto de avaliação para escolher um parâmetro; o ADR registra esse limite.

| Reranker | recall@5 | MRR | nDCG@5 | Limiar | Recall do gate | Precisão do gate | Falsos positivos | p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 96,9% | 0,861 | 0,802 | -3,50 | 93,8% | 77,2% | 18 | 1474 |
| Ajustado | 98,5% | 0,876 | 0,830 | -1,64 | 93,8% | 78,2% | 17 | 1320 |

**Regra (recuperação):** recall@5 ≥ o original, MRR ou nDCG@5 maior, p95 até +20% e teste sintético sem piora. Resultado: recall@5 ok, mrr_ou_ndcg ok, p95 ok, teste_sintetico falhou, falsos_positivos ok. O ajustado é rejeitado.

