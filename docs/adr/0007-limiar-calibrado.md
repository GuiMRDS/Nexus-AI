# ADR 0007 — Limiar de relevância calibrado em −3,5

- **Status:** aceita (2026-12-15)
- **Evidência:** [`2026-12-15_baeddf8_recuperacao`](../resultados/2026-12-15_baeddf8_recuperacao.md) ([curva](../resultados/2026-12-15_baeddf8_recuperacao_limiar.png)) e [`docs/resultados/README.md`](../resultados/README.md#calibração-de-nexus_min_relevance-2026-12-15)

## Contexto

Sem nenhum trecho relevante, a resposta certa é o fallback, e chamar o LLM só abre espaço
para alucinação e custo. O limiar `NEXUS_MIN_RELEVANCE` compara o maior score do cross-encoder
(ADR 0005) com um valor fixo; o valor anterior tinha sido escolhido com poucas perguntas.

## Decisão

Manter **−3,5**, depois de medir a curva com 65 casos que devem e 34 que não devem ser
respondidos:

| Limiar | Passam (devem) | Passam (não devem) | Precisão | Recall | F1 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| −6,0 | 65 | 31 | 67,7% | 100,0% | 0,807 |
| −4,0 | 61 | 23 | 72,6% | 93,8% | 0,819 |
| **−3,5** | 60 | 18 | 76,9% | 92,3% | 0,839 |
| −3,0 | 59 | 16 | 78,7% | 90,8% | 0,843 |
| 0,0 | 47 | 6 | 88,7% | 72,3% | 0,797 |

É o joelho da curva: de −4,0 para −3,5 perde-se 1 caso válido e barram-se 5 indevidos; de −3,5
para −3,0 perde-se 1 (`fat-12`, com a fonte certa em 1º lugar) para barrar só 2.

## Alternativas

- **−3,0** (F1 0,843, praticamente igual): rejeitado por barrar um caso com a resposta certa em
  1º lugar.
- **−6,0** (recall 100%): mandaria 13 casos indevidos a mais ao LLM. Só pode ser adotado se a
  avaliação completa mostrar que os falsos positivos não pioram.
- **Limiar por categoria ou aprendido:** com 99 casos, seria ajustar ao conjunto de avaliação.

## Consequências

- Nenhum limiar separa as classes: limítrofes e adversariais usam o vocabulário do domínio
  (scores de −6,98 a 7,58 entre os que não devem ser respondidos). O limiar barra o claramente
  fora de escopo; o resto depende do LLM e da validação (ADR 0006).
- O limiar vale para este cross-encoder. Um reranker ajustado mudaria a escala (ADR 0004).
- Com chunks de 500 (testados e não adotados, ADR 0001), a curva medida em
  [`2026-12-16_64fffc3_recuperacao`](../resultados/2026-12-16_64fffc3_recuperacao.md) deu, em −3,5,
  precisão 77,2%, recall 93,8% e F1 0,847: o mesmo joelho.
