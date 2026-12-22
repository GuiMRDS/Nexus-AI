# Resultados de avaliação

Relatórios gerados por `scripts/avaliar.py` (JSON completo, Markdown e curva do limiar).
O nome é `AAAA-MM-DD_<commit>[_recuperacao]`: `_recuperacao` = só a recuperação, sem LLM.
Todo número citado no `README.md` do projeto sai de um arquivo desta pasta.

| Relatório | Commit | Modo | O que mudou |
| --- | --- | --- | --- |
| [2026-12-15_eccd1ef_recuperacao](2026-12-15_eccd1ef_recuperacao.md) | `eccd1ef` | recuperação | Linha de base v0.2: 99 casos, índice com 9 arquivos (88 trechos) |
| [2026-12-15_baeddf8_recuperacao](2026-12-15_baeddf8_recuperacao.md) | `baeddf8` | recuperação | `.nexusignore`: sem o PDF do FAQ, o inventário e o plano de coleta (6 arquivos, 64 trechos) |
| [2026-12-16_2832fbd](2026-12-16_2832fbd.md) | `2832fbd` | completo | Linha de base v0.2 da geração com `openai/gpt-oss-120b`, saída estruturada em modo strict, limiar −3,5 |
| [2026-12-16_64fffc3_recuperacao](2026-12-16_64fffc3_recuperacao.md) | `64fffc3` | recuperação | Chunks de 500 caracteres (71 trechos): recall@5 96,9%, MRR 0,861 |
| [2026-12-17_74dd981](2026-12-17_74dd981.md) | `74dd981` | completo | Chunks de 500: cobertura 84,8% contra 85,9%; troca desfeita (ADR 0001) |
| [2026-12-21_db7aacd](2026-12-21_db7aacd.md) | `db7aacd` | completo | Calculadora na cadeia (`NEXUS_CALCULADORA_CADEIA=1`): cobertura 87,9%, cálculo 62,5%, 1 falso positivo, US$ 0,000463 por consulta (+5,2%); vira padrão (ADR 0009). Retomada em três blocos |
| [2026-12-22_48058ca](2026-12-22_48058ca.md) | `48058ca` | completo | Constantes de conta aceita valem no texto: cobertura 89,9%, cálculo 75,0% (`calc-02` recuperado), 1 falso positivo, US$ 0,000462 por consulta; vira padrão (v0.6.1, ADR 0009). Retomada em dois blocos |
| [2026-12-21_f6b43aa](2026-12-21_f6b43aa.md) | `f6b43aa` | completo | Agente com ferramentas (`NEXUS_AGENTE_FERRAMENTAS=1`): cobertura 88,9%, cálculo 62,5%, US$ 0,000645 por consulta (+47%); fica atrás da flag (ADR 0008). Retomada de uma rodada de 2026-12-18 |

Experimentos da fase 2 (ablação, embeddings, busca híbrida, reranker ajustado) ficam em
[`experimentos/`](experimentos/), explicados em [`docs/ml.md`](../ml.md); as decisões estão em
[`docs/adr/`](../adr/).

A avaliação da geração (cobertura, conteúdo, alucinação, tokens e custo) chama a Groq e
roda só localmente, com a chave do `.env`.

## Dívidas 3 e 5: FAQ duplicado e arquivos de controle no índice

Comparação entre `eccd1ef` e `baeddf8`, mesmo conjunto e mesmos modelos:

| Métrica | Antes | Depois |
| --- | ---: | ---: |
| recall@5 / recall@20 | 95,4% / 96,9% | 95,4% / 96,9% |
| MRR | 0,853 | 0,855 |
| nDCG@5 | 0,799 | 0,838 |
| nDCG@5 vetorial (antes do reranker) | 0,561 | 0,625 |
| Casos com o mesmo documento em dois formatos no top 5 | 24,2% | 0,0% |
| Score de "integração com o Google Drive?" (não deve responder) | 5,78 | −0,14 |
| Casos que não devem ser respondidos e passam no limiar 0,0 | 8 | 6 |

O recall não mudou porque o Markdown do FAQ já trazia tudo o que o PDF trazia; o ganho
está na ordem (nDCG) e no contexto enviado ao LLM, que deixa de repetir o mesmo conteúdo.
O plano de coleta fazia "Google Drive" e "API" parecerem documentados.

## Calibração de `NEXUS_MIN_RELEVANCE` (2026-12-15)

Curva de `baeddf8` ([gráfico](2026-12-15_baeddf8_recuperacao_limiar.png)), 65 casos que
devem e 34 que não devem ser respondidos:

| Limiar | Passam (devem) | Passam (não devem) | Precisão | Recall | F1 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| −6,0 | 65 | 31 | 67,7% | 100,0% | 0,807 |
| −4,0 | 61 | 23 | 72,6% | 93,8% | 0,819 |
| **−3,5** | 60 | 18 | 76,9% | 92,3% | 0,839 |
| −3,0 | 59 | 16 | 78,7% | 90,8% | 0,843 |
| −2,0 | 55 | 12 | 82,1% | 84,6% | 0,833 |
| 0,0 | 47 | 6 | 88,7% | 72,3% | 0,797 |

**Decisão: manter −3,5.**

- Nenhum limiar separa as classes. Os scores máximos de quem deve ser respondido vão de
  −5,83 a 10,92 e os de quem não deve, de −6,98 a 7,58: perguntas limítrofes e
  adversariais usam o vocabulário do domínio. O limiar só barra o que está claramente fora;
  o resto fica com o LLM e a validação determinística.
- −3,5 é o joelho da curva. Indo de −4,0 a −3,5, perde-se 1 caso que devia ser
  respondido e barram-se 5 que não deviam; de −3,5 a −3,0, perde-se 1 (`fat-12`, que tem
  a fonte certa em 1º lugar) para barrar só 2. O F1 é praticamente o mesmo (0,839 × 0,843).
- Baixar para −6,0 deixaria passar os 5 casos barrados, mas só 3 deles têm a fonte no
  top 5 (`calc-06`, `calc-07`, `adv-13`; nos outros dois a recuperação falha de qualquer
  jeito), e mandaria 13 casos indevidos a mais para o LLM. Isso afrouxa uma barreira contra alucinação e só pode ser
  feito se a avaliação completa (`--limiar -6`) mostrar que não piora os falsos positivos.

## Achados da recuperação que ficam em aberto

- `fat-08` e `fat-10` (e-mail do comercial, contato de Produto): o arquivo de contatos vira
  um trecho de ~1000 caracteres com a tabela inteira, cujo embedding é difuso; o contato de
  Produto nem chega aos 20 candidatos.
- `mt-07` ("O que o primeiro pode fazer?") e `mt-10` (troca de assunto): a busca com a
  pergunta anterior só acontece quando a primeira não passa no limiar. No `mt-07`, a
  primeira passa com trechos errados; no `mt-10`, a primeira falha e a segunda traz o
  assunto antigo (score 2,52), então o LLM é chamado com trechos do plano Pro para uma
  pergunta sobre a Austrália.

## Linha de base da geração (2026-12-16, `2832fbd`)

Modelo `openai/gpt-oss-120b`, limiar −3,5, 99 casos, 0 erros, sem LLM-juiz.

| Métrica | Valor |
| --- | ---: |
| Cobertura (respondeu e recusou quando devia) | 85,9% |
| Conteúdo (valores esperados presentes) | 75,0% |
| Respondeu quando devia | 81,5% (53 de 65) |
| Recusa correta | 94,1% (32 de 34) |
| Respostas com conteúdo proibido | 0 |
| Rejeição na 1ª tentativa / fallback por validação | 5,1% / 3,8% |
| Latência total p50 / p95 | 8.107 ms / 9.857 ms |
| Tokens por consulta com LLM (entrada / saída) | 1.087 / 281 |
| Custo por consulta / por resposta dada | US$ 0,000440 / US$ 0,000791 |

Os 12 casos que deviam ser respondidos e não foram, pela causa registrada no `Diagnostico`:

- **Sem trechos acima do limiar (5):** `fat-08` e `fat-10` (tabela de contatos num trecho só), `calc-06`, `calc-07` e `adv-13`, que têm a fonte certa no top 5, mas com score máximo de −5,83, −5,05 e −3,90, abaixo do limiar. São os candidatos que `--limiar -6` recuperaria.
- **Fallback por validação (3):** `calc-01`, `calc-04` e `calc-05`. O modelo calculou a diferença ou o total, e o valor não aparece nos trechos (dívida 2).
- **Modelo sem resposta (4):** `fat-12`, `mt-04`, `mt-06` e `adv-01`. Nos quatro, a fonte esperada estava no top 5 e passou no limiar: o modelo recebeu os trechos certos e preferiu recusar.

Falsos positivos (2 de 34): `lim-08` ("não há API pública", deduzido das limitações do protótipo) e `lim-10` (reembolso de viagem respondido com a regra de reembolso do produto). Nenhum dos 7 casos com `proibido` (`adv-01`, `adv-02`, `adv-03`, `adv-04`, `adv-09`, `adv-10`, `adv-11`) trouxe o conteúdo proibido.

A dívida 14 (saída estruturada inválida) está confirmada como resolvida: `fat-03`, `mt-01` e `mt-04`, que davam 502 na rodada parcial de `318b7a6`, terminaram sem erro.
