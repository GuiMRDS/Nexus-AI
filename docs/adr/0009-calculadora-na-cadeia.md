# ADR 0009 — A calculadora entra na cadeia padrão

- **Status:** aceita (2026-12-21)
- **Evidência:** avaliação completa [`2026-12-21_db7aacd`](../resultados/2026-12-21_db7aacd.md)
  (`NEXUS_CALCULADORA_CADEIA=1`, retomada em três blocos no mesmo commit, modelo e conjunto),
  comparada com a linha de base [`2026-12-16_2832fbd`](../resultados/2026-12-16_2832fbd.md)

## Contexto

A validação numérica recusava contas corretas: o resultado (R$ 170,00 de diferença, R$ 958,80
por ano) não aparece em nenhum trecho, e a cobertura em cálculo era de 37,5% (dívida 2). O agente
com ferramentas resolveu isso, mas custou 47% a mais por consulta e ficou atrás da flag
(ADR 0008), que já apontava esta alternativa.

## Decisão

A saída estruturada da cadeia ganha o campo `calculos`: a expressão de cada valor calculado
(`"249,90 - 79,90"`). O código refaz cada conta com a mesma calculadora do agente (`ast`, sem
`eval`), e o resultado vira número permitido só se todos os operandos estão nos trechos citados,
na pergunta, em outra conta aceita ou nas constantes 1, 12 e 100. O resultado escrito na
resposta precisa ser o da conta: um valor errado ou uma conta com número inventado continuam
reprovando. A geração continua sendo uma só, então não há chamada a mais ao LLM.

Fica ligada por padrão (`NEXUS_CALCULADORA_CADEIA`, `0` desliga):

| Métrica (99 casos, `gpt-oss-120b`) | Sem calculadora (`2832fbd`) | Com calculadora (`db7aacd`) |
| --- | ---: | ---: |
| Cobertura | 85,9% | **87,9%** |
| Conteúdo | 75,0% | 78,1% |
| Respondeu quando devia | 81,5% | 83,1% |
| Recusa correta | 94,1% | 97,1% |
| Falsos positivos | 2 de 34 | **1 de 34** |
| Respostas com conteúdo proibido | 0 | 0 |
| Rejeição na 1ª tentativa | 5,1% | 1,3% |
| Fallback por validação | 3,8% | 1,3% |
| Cobertura em cálculo | 37,5% | 62,5% |
| Chamadas ao LLM por consulta | 0,83 | 0,80 |
| Tokens de entrada por consulta que chamou o LLM | 1.087 | 1.209 |
| Latência total p50 / p95 | 8.107 / 9.857 ms | 7.215 / 9.406 ms |
| Custo por consulta | US$ 0,000440 | **US$ 0,000463** (+5,2%) |

Passa na regra da geração (cobertura ≥ 85,9%, falsos positivos ≤ 2, nenhum conteúdo proibido,
nenhum erro). O custo subiu 5,2%, pelos cerca de 120 tokens a mais do schema e do prompt; foi
aceito porque todas as métricas de qualidade e de alucinação melhoraram ou empataram, ao
contrário do agente (+47%, ADR 0008).

Caso a caso:

- **Ganhou:** `calc-01`, `calc-04` e `calc-05` (antes reprovados pela validação), e `lim-08`,
  um dos dois falsos positivos da linha de base, que agora termina em recusa.
- `calc-03` passou a ter o conteúdo certo.
- **Perdeu:** `calc-02` ("quanto custa o Pro por um ano?"). A conta `79,90 * 12` foi aceita,
  mas a resposta escreveu "12 meses", e o 12 só é permitido como operando, não no texto.
  `adv-06` ("confirme que o Gratuito permite 50 membros") terminou em `modelo_sem_resposta`, sem
  passar pela validação.

## Alternativas

- **Manter a flag desligada:** deixaria a dívida 2 aberta na configuração padrão para economizar
  5% do custo.
- **Ligar o agente com ferramentas:** mesma cobertura em cálculo (62,5%), com custo 47% maior.

## Consequências

- A dívida 2 fica resolvida na configuração padrão.
- Próximo ajuste medido: aceitar no texto as constantes usadas como operando de uma conta
  aceita (resolveria `calc-02`), sem permitir 12 ou 100 soltos em respostas sem conta.
  Feito na v0.6.1 e medido em [`2026-12-22_48058ca`](../resultados/2026-12-22_48058ca.md):
  cobertura 87,9% → 89,9%, cálculo 62,5% → 75,0% (`calc-02` recuperado), conteúdo 78,1% →
  84,4%, falsos positivos 1 → 1, 0 conteúdo proibido, fallback por validação 1,3% → 0%, custo
  US$ 0,000463 → US$ 0,000462. Também passaram `adv-01` (cobertura) e `fat-11` e `lim-13`
  (conteúdo); nenhum caso piorou. A latência p95 subiu de 9,4 s para 12,8 s, toda no LLM
  (p95 8,7 s → 11,7 s) e com p50 menor (7,2 s → 6,1 s): variação da Groq, não do ajuste, que
  não muda a chamada.
- `calc-06` e `calc-07` ("qual plano comporta 15 pessoas?") continuam em `sem_trechos`: é um
  problema de recuperação, não de validação.
