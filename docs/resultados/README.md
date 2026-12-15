# Resultados de avaliação

Relatórios gerados por `scripts/avaliar.py` (JSON completo, Markdown e curva do limiar).
O nome é `AAAA-MM-DD_<commit>[_recuperacao]`: `_recuperacao` = só a recuperação, sem LLM.
Todo número citado no `README.md` do projeto sai de um arquivo desta pasta.

| Relatório | Commit | Modo | O que mudou |
| --- | --- | --- | --- |
| [2026-12-15_eccd1ef_recuperacao](2026-12-15_eccd1ef_recuperacao.md) | `eccd1ef` | recuperação | Linha de base v0.2: 99 casos, índice com 9 arquivos (88 trechos) |
| [2026-12-15_baeddf8_recuperacao](2026-12-15_baeddf8_recuperacao.md) | `baeddf8` | recuperação | `.nexusignore`: sem o PDF do FAQ, o inventário e o plano de coleta (6 arquivos, 64 trechos) |

A linha de base da geração (cobertura, conteúdo, alucinação, tokens e custo) depende da
Groq e roda pelo workflow manual **Avaliação** (`.github/workflows/avaliacao.yml`).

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
