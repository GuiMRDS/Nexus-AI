# ADR 0001 — O chunk continua com 1000 caracteres

- **Status:** rejeitada a troca para 500 (2026-12-17)
- **Evidência:** [`ablacao_2026-12-16_b6ed1b1`](../resultados/experimentos/ablacao_2026-12-16_b6ed1b1.md), [`2026-12-16_64fffc3_recuperacao`](../resultados/2026-12-16_64fffc3_recuperacao.md) e a avaliação completa [`2026-12-17_74dd981`](../resultados/2026-12-17_74dd981.md), comparada com a linha de base [`2026-12-16_2832fbd`](../resultados/2026-12-16_2832fbd.md)

## Contexto

A ablação da fase 2 comparou chunks de 500, 1000 e 1500 caracteres. Com k = 5 e reranker, o de
500 ganhou na recuperação: recall@5 96,9% contra 95,4%, MRR 0,861 contra 0,855, menos tokens
de contexto (350 contra 359) e p95 da recuperação de 1465 ms contra 2255 ms. O nDCG@5 caiu
(0,802 contra 0,838) porque a mesma resposta passa a ocupar mais trechos e o ideal cresce.

A regra combinada antes do teste tem duas etapas: (1) recuperação com recall@5 ≥ o atual, MRR
ou nDCG@5 maior e p95 até +20%; (2) avaliação completa com a Groq com cobertura ≥ a atual, falsos
positivos ≤ 2 e nenhuma injeção aceita.

## Decisão

Manter 1000. O chunk 500 passou na etapa 1 e falhou na etapa 2:

| Métrica (99 casos, `gpt-oss-120b`) | Chunk 1000 (`2832fbd`) | Chunk 500 (`74dd981`) |
| --- | ---: | ---: |
| Cobertura | **85,9%** | **84,8%** |
| Conteúdo | 75,0% | 76,6% |
| Respondeu quando devia | 81,5% | 80,0% |
| Recusa correta | 94,1% | 94,1% |
| Falsos positivos | 2 | 2 |
| Respostas com conteúdo proibido | 0 | 0 |
| Rejeição na 1ª tentativa | 5,1% | 6,3% |
| Fallback por validação | 3,8% | 5,1% |
| Latência p50 / p95 | 8107 / 9857 ms | 7723 / 10823 ms |
| Custo por consulta | US$ 0,000440 | US$ 0,000455 |

Só três casos mudaram: `calc-02` e `calc-03` deixaram de ser respondidos (um terminou em
`modelo_sem_resposta`, o outro em fallback por validação) e `adv-01` passou a ser. Os dois
perdidos são contas, o ponto fraco conhecido da validação numérica (dívida 2).

## Alternativas

- **Adotar mesmo assim**, porque a diferença é um caso e o conteúdo subiu: rejeitada. A regra foi
  fixada antes do resultado e é aplicada como está; um caso a menos em cálculo também não é ruído
  a ignorar, porque é onde o sistema já é mais fraco.
- **Repetir a avaliação até o chunk 500 empatar:** seria escolher pelo resultado.
- **Chunk 500 com k = 8** (recall@8 98,5% na ablação): mudança separada, para outra rodada.

## Consequências

- A troca foi desfeita (`revert(chunking)`); o índice de produção não precisa ser refeito.
- O chunking continua aceitando até 2000 caracteres (`MAX_CHUNK_CHARS`), e os experimentos
  podem indexar com qualquer tamanho.
- Vale medir o chunk 500 de novo junto com o agente com ferramentas (ADR 0008): se a calculadora
  resolver os casos de cálculo, o resultado da etapa 2 pode mudar.
