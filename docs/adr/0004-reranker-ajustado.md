# ADR 0004 — O reranker ajustado com perguntas sintéticas não entra

- **Status:** rejeitada (2026-12-16)
- **Evidência:** [`reranker_ajuste_chunk500_2026-12-16_33ed73a`](../resultados/experimentos/reranker_ajuste_chunk500_2026-12-16_33ed73a.md)
- **Dados:** `data/treino_reranker/` (perguntas, metadados da geração e pares com a divisão)

## Contexto

O reranker (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`) foi treinado em MS MARCO traduzido, não
nos documentos do Nexus_IA. A fase 2 pediu um ajuste fino com perguntas sintéticas geradas por um
LLM, separadas da avaliação, treinado em CPU e comparado com o original.

Desenho combinado antes de treinar:

- **Gerador:** `qwen/qwen3.8-27b` (outra família e outra cota que o `gpt-oss-120b` do agente),
  com o prompt versionado `src/maintenance/prompts/gerar_perguntas_v1.md`. Uma chamada por seção,
  com a resposta curta copiada literalmente do texto. O gerador não vê a avaliação.
- **Vazamento:** perguntas com cosseno ≥ 0,85 (MiniLM) contra qualquer pergunta da avaliação são
  descartadas. Foram 29 de 153; sobraram 124.
- **Pares:** o positivo é o trecho (chunk 500, o candidato da ablação na época; o ADR 0001 depois
  manteve 1000) que contém a resposta curta. Até 4 negativos
  difíceis entre os 10 primeiros do pipeline atual, tirando os que contêm a resposta, para não
  ensinar que um trecho correto é errado.
- **Divisão:** 70/15/15 **por trecho positivo**, estratificada por arquivo, semente 42. Todas as
  perguntas de um trecho ficam no mesmo lado, e o teste mede trechos que o modelo nunca viu.
  Resultado: 95 pares de treino (41 trechos), 15 de validação (8) e 14 de teste (8).
- **Treino:** BCE, 1 saída, lr 2e-5, lote 16, até 2 épocas, melhor checkpoint pelo MRR da
  validação. O laço é PyTorch puro porque o `CrossEncoderTrainer` exige o pacote `datasets`, que
  importa o pandas, e a DLL do pandas é bloqueada pelo Smart App Control na máquina de
  desenvolvimento. Treino em 221 s de CPU.
- **Regra para entrar:** recall@5 ≥ o original, MRR ou nDCG@5 maior, p95 até +20%, teste
  sintético sem piora, e depois a avaliação completa com a Groq.

## Decisão

Não adotar. O resultado no conjunto oficial foi bom, mas o controle de overfitting falhou:

| Medida | Original | Ajustado |
| --- | ---: | ---: |
| MRR na validação sintética | 0,790 | 0,911 |
| **MRR no teste sintético** | **0,905** | **0,863** |
| recall@5 oficial | 96,9% | 98,5% |
| MRR oficial | 0,861 | 0,876 |
| nDCG@5 oficial | 0,802 | 0,830 |
| Falsos positivos do gate | 18 | 17 |
| Limiar | -3,50 | -1,64 (recalibrado) |
| p95 da recuperação | 1474 ms | 1320 ms |

A validação subiu de 0,790 para 0,911 e o teste caiu: o modelo aprendeu os trechos que viu,
e generalizou pior para os que não viu. Com 41 trechos de treino isso era o risco esperado.

## Alternativas

- **Adotar pelo resultado oficial:** rejeitada. O limiar do ajustado foi recalibrado nos próprios
  99 casos oficiais (a escala dos logits muda com o treino), então o oficial deixou de ser uma
  medida independente; o teste sintético era a única medida limpa, e ela piorou.
- **Tentar outras sementes ou épocas até o teste melhorar:** rejeitada. Seria escolher o modelo
  pelo teste, que deixaria de medir generalização.
- **Treinar com a divisão por pergunta:** daria números melhores, porque perguntas do mesmo
  trecho cairiam no treino e no teste, e mediria memorização.

## Consequências

- O reranker original continua; nenhum peso novo precisa ser distribuído (HF Hub ou OCI).
- O pipeline de geração, pares e treino fica no repositório e testado
  (`maintenance/treino_reranker.py`, `scripts/experimentos/reranker_*.py`): com mais documentos,
  e portanto mais trechos de treino, o experimento pode ser repetido.
- O teste sintético tem só 14 pares em 8 trechos: a diferença de 0,04 de MRR é pequena e ruidosa.
  Mesmo assim, a regra foi fixada antes do resultado e é aplicada como estava.
