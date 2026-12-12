# Consolidação — hardening completo antes de merge

**Data:** 2026-12-10  
**Base:** `integration/consolidate-features` @ `6b6f1f70e618e4beba17555a7a08e230641c8635`  
**Abordagem aprovada:** hardening completo, sem novas features  
**Estado:** aprovado em 2026-12-10

## 1. Intenção

Sanar código e documentação da consolidação antes de qualquer merge. O trabalho não termina com testes focados nem com a ausência de novas falhas: exige-se a resolução dos resíduos conhecidos, contratos de segurança preservados e uma suíte final sem falhas nem erros.

## 2. Baseline comprovada

Execução atual na base, em 2026-12-10:

```text
py -3.14 -m pytest -q -m "not live_provider"
46 failed, 2723 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors in 1220.88s (0:20:20)
```

A decomposição é 45 falhas de fingerprints, 1 falha ambiental Drex e 3 erros de research. Não se usará a reconstrução histórica 45F+3E como substituto dessa baseline.

A worktree de integração também contém problemas documentais já corrigidos apenas no checkout principal: `.env.example` inseguro, automação/IA/alertas desatualizados, histórico misturado a runbooks e PR body desatualizado.

## 3. Registro completo do escopo

### A. G2 — economia do backtest

- USD fixo, bid atual e taxas de fallback no engine;
- policy aprovada não consumida e direcionais não propagados;
- MTM, adverse excursion e fechamento forçado sem direcionais;
- erro com tipo inconsistente (`BacktestResult` versus dict);
- resultado/relatório sem economia, custos e snapshot;
- matriz agregando runs falhos/não verificados;
- inventário histórico não-USD ainda não produzido.

### B. DST-shadow e intents

- nenhum hook de captura no worker;
- nova semântica de fechamento sem feed/toast ainda não coberta pela captura;
- guards de `intent_inputs` ausentes e `open_sig` sem `time` sem comportamento seguro explícito;
- ramo morto após o `continue` de fechamento.

### C. Research/fingerprints

- 17 dependências locais fora do escopo;
- `CodeBaseline` sem `hash_basis` consumido;
- fixture e benchmark com carregamento duplicado;
- geração e aprovação de manifesto ainda não separadas;
- texto editorial mistura deltas 522/468/54/106 com 587/469/118/41;
- contagens históricas não são prova da baseline atual.

### D. Higiene e documentação

- `test_reviewer_uses_actual_drex_version` depende de `.env.ai`;
- `.env.example` permite comandos e ntfy por default;
- automação, alertas, IA, quick start e fonte oficial desatualizados;
- documentação vigente/histórica sem taxonomia;
- relatório de resíduos e `pr-body.md` desatualizados;
- menores documentais adiados na revisão anterior agora entram no escopo.

## 4. Abordagem

Sequência por dependência e risco:

1. **G2 monetário:** policy/gate, direcionais, erros, relatório e matriz.
2. **DST-shadow e intents:** captura fail-open, fechamento sem alerta, guards e Drex hermético.
3. **Research:** consumidor `hash_basis`, helper compartilhado e preparação do manifesto.
4. **Documentação:** template, guias, histórico, relatório e PR body.
5. **Manifesto research por último:** geração proposta, revisão humana e assinatura separada.
6. **Gate final:** suíte completa, Node, build, links, diff e revisão independente.

O manifesto fica por último porque G2/DST alteram arquivos dentro da clausura. A assinatura exige código final limpo e commitado e nunca será feita pelo assistente sem aprovação explícita do usuário.

## 5. Restrições

- Sem novas features, novos providers, novas coletas MT5, novos modelos de custo ou alteração de buffer nesta tarefa.
- Não restaurar o engine legado nem reintroduzir cola de compatibilidade rejeitada.
- Não inventar taxa, preço, aprovação, aceite operacional ou evidência.
- Não editar baselines/evidências históricas no lugar; usar addendums e arquivos aditivos.
- Não esconder falha em skip, filtro ou redução de cobertura de teste.
- Não abrir MT5, serviços ou providers reais; testes usam fakes e arquivos temporários.
- Não fazer merge/push/commit sem confirmação específica do usuário no momento da ação.
- Não mexer no checkout principal nem nas branches de origem; todo o trabalho fica na worktree de integração.

## 6. Critérios de prontidão

Só será permitido avaliar merge quando todos forem verdadeiros:

1. G2, shadow, intent e Drex têm regressões RED→GREEN e comportamento confirmado.
2. A matriz exclui falhas/bloqueados e nenhum P&L não verificado é apresentado como número plausível.
3. `hash_basis` tem testes LF, CRLF, misto e arquivo neutro; fixture e benchmark compartilham o mesmo carregamento.
4. O manifesto final foi gerado após o código, revisado pelo usuário e assinado em etapa separada; geração sem aprovação não autoriza produção.
5. Template e documentação estão coerentes e links locais válidos.
6. `pytest -m "not live_provider"` termina com **0 failed/0 errors**, Node e build passam, `git diff --check` passa.
7. Revisão independente não encontra Critical/Important sem correção.
8. PR body e evidência final descrevem HEAD, testes e limites reais.

Se a aprovação do manifesto ou qualquer gate não ocorrer, o trabalho permanece **não pronto para merge**, sem exceção.

## 7. Subprojetos

- `2026-12-10-g2-economics-remediation-design.md`
- `2026-12-10-dst-shadow-remediation-design.md`
- `2026-12-10-research-baseline-remediation-design.md`
- `2026-12-10-documentation-hardening-design.md`
