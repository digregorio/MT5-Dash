# Review independente — resíduos da consolidação de branches (2026-12-10)

**Para quem revisa sem acesso ao histórico da sessão.** Este relatório descreve,
com evidência e exemplos de código, os 5 problemas conhecidos que sobraram na
branch `integration/consolidate-features` (HEAD `6d2eb86`, 264 commits à frente
da `main` `a5522bf`, que **não** foi movida), como resolvê-los e por quê.
Nada disto foi aplicado: a integração foi feita por merge puro (lado existente
verbatim por hunk, legado descartado); tudo abaixo é **proposta** para os donos
de cada subsistema aprovarem e implementarem.

Contexto mínimo: o repo é o MT5-Dash (dashboard/trading). Sete branches de
feature nasceram de um tronco comum (`15bb796`, 2026-11-27) e foram mergeadas
em sequência. Onde os dois lados divergiam, ficou o lado **mais novo** segundo
datas e specs do próprio repo; o legado foi descartado com seus testes.

| # | Resíduo | Severidade | Tipo | Dono natural |
|---|---|---|---|---|
| 1 | Fingerprints do research falham fechados (45F+3E) | Alta p/ research, zero p/ produção | baseline vencido | research |
| 2 | Captura DST-shadow não ligada ao worker | Média (subssistema morto em produção) | fiação perdida no merge | DST |
| 3 | `intent_inputs` quebrava com stubs de warmup | **Resolvido na árvore final** (ver seção 3) | bug pré-existente já corrigido pelo merge forense | ICT/DST |
| 4 | Guard de moeda G2 não ligado no engine modular | **Alta** (P/L em moeda errada silencioso) | fiação perdida no merge | backtest/forense |
| 5 | Teste `drex_version` depende de `.env.ai` presente | Baixa (higiene de teste) | ambiental | IA |

Ordem recomendada de ataque: **4 → 2 → 1 → 5** (correção de dinheiro
primeiro; habilitação do research depois). O item 3 já está resolvido na
árvore final — só falta o teste de guarda descrito na seção 3.

---

## 1. Fingerprints do research: manifesto de 01/12 não cobre o código mergeado

### Sintoma (evidência)

```
E   services.research.contracts.ResearchError: unfingerprinted_dependency: services/ict/vp_runner.py
E   services.research.contracts.ResearchError: unfingerprinted_dependency: services/dst_shadow_dashboard.py
```

45 testes falhando + 3 erros de fixture, todos com essa assinatura:
`test_artifacts` (9), `test_runner` (7), `test_scheduling` (12), `test_reporting`
(3F+3E), `test_cli` (1), `test_evaluation` (1), `test_execution_isolation` (1),
`test_end_to_end` (8), `test_research_dashboard` (1). Os outros ~786 testes de
research passam.

### Como o mecanismo funciona (o suficiente para decidir)

`services/research/fingerprints.py::capture_code` (linha 173) prova a identidade
do código antes de qualquer run de pesquisa — desenho **fail-closed**:

```python
for name in sorted(baseline.source_manifest):          # escopo aprovado
    sources[name] = _hash(p)                            # re-hash de tudo que foi aprovado
    parsed[name] = _imports_and_resources(name, ...)    # AST: imports + leituras de recurso
...
for local in resolved[key]:
    if local not in sources:
        raise ResearchError('unfingerprinted_dependency', local)   # linha 208
```

Ao final, todo módulo local já carregado em `sys.modules` também precisa estar
no escopo. A lista aprovada mora em `docs/research/baselines/2026-12-01.json`
(schema: `{commit: "15bb796…", source_manifest: {path: sha256}, approval_reference,
approved_patch_hashes}` — 522 arquivos, aprovada em 01/12). Os testes montam o
escopo assim (`tests/research/runner_fixture.py:21-30`):

```python
def baseline():
    original = json.loads((ROOT/'docs/research/baselines/2026-12-01.json').read_text(...))
    names = set(original['source_manifest'])
    for d in ('services/research', 'tests/research'):
        names.update(p.relative_to(ROOT).as_posix() for p in (ROOT/d).rglob('*.py'))
    names.update(('services/ict/replay.py', 'scripts/benchmark_research.py',
                  'api/research.py', 'services/research_dashboard.py',
                  'scripts/research_dashboard.py', 'tests/test_research_dashboard.py',
                  'tests/test_research_api.py'))
    return CodeBaseline(original['commit'], {n: sha256(...) for n in sorted(names)}, ...)
```

### Causa raiz

O merge trouxe código **posterior a 01/12** para dentro do fecho de imports de
fontes já aprovadas (ex.: `api/main.py` e `services/ict/*` passaram a importar os
módulos de Value Profile; o dashboard pesquisa importa `dst_shadow_dashboard`).
Recalculando a clausura sobre a árvore final, faltam declarar **17 arquivos**:

```
services/ai/runtime.py            services/dst_shadow_dashboard.py
services/backtest_adapters.py     services/economics_policy.py
services/backtest_contract.py     services/ict/ai_cohorts.py
services/backtest_matrix.py       services/ict/ai_command.py
services/context/shared_contract.py
services/ict/value_profile.py     services/ict/vp_api.py
services/ict/vp_observations.py   services/ict/vp_runner.py
services/ict/vp_metrics.py        services/dst_shadow_filters.py
services/storage/dst_shadow_store.py
tests/test_ict_vp_storage.py
```

Nenhum deles é defeito: são features legítimas mergeadas. O desenho fail-closed
está se comportando como especificado — falta **reaprovar o escopo**.

### Proposta (conforme a convenção do próprio repo)

O histórico do repo já resolveu isso três vezes com **manifestos aditivos**:
`2026-12-02-offline-7-9.json`, `2026-12-02-offline-metrics.json`,
`2026-12-03-*.json` — sempre preservando o baseline anterior intacto e ligando
o novo a ele ("does not retroactively rewrite earlier approvals",
`docs/superpowers/plans/2026-12-03-historical-evaluation.md:44`). Seguir o mesmo
ritual:

```bash
# 1) gerar o manifesto aditivo — árvore LIMPA e commitada, clausura calculada (nunca lista manual)
python - <<'PYEOF'
import hashlib, json, os, subprocess
from pathlib import Path

# 0) árvore limpa: o campo commit precisa corresponder aos bytes hasheados
assert subprocess.run(['git','status','--porcelain'],capture_output=True,text=True).stdout.strip() == '', \
    'árvore não está limpa — commite antes de gerar o manifesto'
# (o assert de EOL vem depois de `man` calculado, restrito às chaves dele)
HEAD = subprocess.run(['git','rev-parse','HEAD'],capture_output=True,text=True).stdout.strip()

def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

base = json.loads(Path('docs/research/baselines/2026-12-03-integration-sources.json').read_text(encoding='utf-8'))
man0 = base['source_hashes']  # predecessor = FIM DA CADEIA (587 chaves), nao o manifesto de 01/12

# 1) clausura calculada (mesma regra do capture_code: imports estáticos de fontes declaradas)
import sys; sys.path.insert(0, '.')
from services.research.fingerprints import _imports_and_resources, _local_paths
ROOT = Path('.').resolve()
declared = set(man0)
for d in ('services/research', 'tests/research'):
    declared.update(x.relative_to(ROOT).as_posix() for x in (ROOT/d).rglob('*.py'))
declared.update(('services/ict/replay.py','scripts/benchmark_research.py','api/research.py',
                 'services/research_dashboard.py','scripts/research_dashboard.py',
                 'tests/test_research_dashboard.py','tests/test_research_api.py'))
inventory = set()
for root, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d not in ('.git','__pycache__','node_modules')]
    for fn in files:
        if fn.endswith('.py'): inventory.add((Path(root)/fn).relative_to(ROOT).as_posix())
novos = set()
while True:
    frontier = set()
    for name in declared | novos:
        for mod in _imports_and_resources(name, (ROOT/name).read_text(encoding='utf-8-sig'))[0]:
            for local in _local_paths(mod, name.rpartition('/')[0], inventory):
                if local not in declared and local not in novos: frontier.add(local)
    if not frontier: break
    novos |= frontier
assert not (novos & set(man0)), 'colisão: novo já declarado'

# 2) supersede explícita: hash antigo == predecessor E bytes realmente mudaram.
#    Qualquer divergência fora desta lista ABORTA (não vira aprovação silenciosa).
SUPERSEDE = {
    'api/main.py': '103d7e2f46920cce2539359a3cbc9e360a9d044879fdecaa77e92504810de458',
    'config.py': 'd48d660d3cf3358fb8e8fb545d77f5c9313af9993077d2a3dcdee2c3810add47',
    'scripts/benchmark_research.py': '857d5251e2d29a5e2ba84e4749d65aa4ea2f4c73482316af2a8e0bc6c017f697',
    'services/ai/drex_adapter.py': '272130971c92fd409bc689871c90a12b6a06e0a7b9d517d5385b2b173e566cce',
    'services/ai/settings.py': '4e8b03293ca5e0b3dc642d38927c53c0dd9849fb1e7c289d0915c6d60115c81f',
    'services/ai/vyce_client.py': 'bf38264e5825f75bd4d6f0af2f5c1edd8768b820f7b2a5aac80eaf88634be37a',
    'services/alert_service.py': '13765eccb8c8283e08c108efd3aac2bebbc176b399afa65783dc878370940fdc',
    'services/automation_control.py': '1fbd72b1250ef10b334da4103d45d842295536575cefca5f7ba7b8b21f1ebecb',
    'services/automation_domain.py': 'b28823a941684e3902c9297a511ca49c45be16293da8f8f181ea75928a7af9b1',
    'services/automation_watch.py': '1cc4f1ca79821d6669748e1ff3c734a7499a9766c65746ece6f9874a48e71207',
    'services/backtest/engine.py': 'ac5ebcc991dfd1af89eac1fb1838ad7bc2cd82164f9a045ba13735e857606059',
    'services/backtest/facade.py': '00f076c4d6d407091d6610f5ae288c3d7dacd6bbdd747c4e8f86a37b88264d4a',
    'services/backtest/metrics.py': 'f4cc1aa3779d82db7930c22cd811304fc8ddb3790e5688e24280e1b3ce6676d8',
    'services/backtest/models.py': '9499c51c5f5a6d9e3aaa47e16759c1c9687f606355556d739be71fc80e2043fc',
    'services/backtest/profit.py': '27d39d725027dc54df8fe9a74bc1704fc8c722b28820dd5b1be4ec41a02a7bdc',
    'services/backtest/reporting.py': '5fca8d6434660e307c853f66478d4f3f94dfec42aef18609cb24af95319d6666',
    'services/dema_supertrend_indicators.py': 'b5bfeac4f944341990160f927e1dfe5bddca6bc9888bd65bb478de2996022edc',
    'services/dema_supertrend_tracker.py': '8acbe6c4aa503256f9347b605bcada60f002632be00f83d6cd9f3af2b328d6ea',
    'services/economic_calendar_service.py': '92ebf2c03057c903b5b2a2f58e93c41fe2ff3475528211da6b86f0d9a2b4b62f',
    'services/ict/ai_maintenance.py': '823ddcb3ff2f8d7b132ab0e677d1f0a89c2aa9bf2e755e16f26652310f284077',
    'services/ict/ai_reviewer.py': 'ac409814676a07dbdf14086bcc16333b661d2195232d0b332a69d52b5db7deb3',
    'services/ict/alert_worker.py': 'b64f73b19ed2899c2fb5b8316d235c4ae1123a970f0a2d51c51225da7ddd290e',
    'services/ict/backfill.py': 'a5796ad222896b91145a81e2c1140e8cc7a93b4d64ad689a2f7d79f5494ee0ee',
    'services/ict/replay.py': 'dd118389d0f740874f430edbff4323140fcd3c381ca607f71acf9258e43b4c25',
    'services/ict/reports.py': '5f426072ebb9d5c4ea03be35b90321994a127d72d9f99a6c7a7e7f2fd5795d47',
    'services/ict/review_payload.py': '40f199401b43cae92d0944ecd8129536d29c4010b49299a1c444ffb97c12bf89',
    'services/ict/shadow.py': '3bd3beb6d957646a3be740ff05637abcb0b788c31bff5dc17af49f2052aef2dc',
    'services/market_close_service.py': '3dab8271032a24a97b0b8ea711871964afc92df8e881602f4701f3b49165c547',
    'services/mt5_service.py': 'f83ebbedf47fc37c2115b933aaf5078d504b58b466c7239f8ee9a29daca09cd4',
    'services/notification_service.py': 'cf74042e1bc5f58fe14497d1b00d1ee82a58ee40ab5eb599d0d32bd23aaab21c',
    'services/operational_runtime.py': '4b8a78a451ba0058d8ea1bafa9adefc8edd00992acdd1bb0f96a4a7bfb2e1702',
    'services/pre_trade_risk.py': '4787f5af302e0d1b83a853331f835b25581d3f454f0a2c6aa108eb44f04afc25',
    'services/research/__init__.py': '60aed83226f2b9e1714578a9f7f4f710f2d8c17ce1b9c5b3161c5799564ca300',
    'services/research/__main__.py': 'ccc3346a020d41e760ac2df054fe0576a8f13dcc71720bfdbd650bf7b302dba4',
    'services/research/acquisition.py': '0317f3087efd2490f4bd4b6da7ec2b5281e0d077a718034e20d0e03db9899bc1',
    'services/research/adapters/__init__.py': 'c225c99d973c815432a1a39e5b2a899b3773e4e0cac4fb217b35a4509297229d',
    'services/research/adapters/base.py': 'cb9fdcc02341d594ffd7fc47507b5676797368e6ee8d4d0caf490e3f0e4d005a',
    'services/research/adapters/dst.py': '700639f9f5fb99c8ea01ec59b943553eb082bacaf072ea17a82e2300d86e7037',
    'services/research/adapters/ict.py': 'f553108f67c1b3a68e47cfc1c0cba50e191b83a112eedc1f4d7edbbd57745e64',
    'services/research/archive.py': 'f22a540c396cde6592bfebec5852c826eb2927bffb65a9f1bde7d3a7314e6a96',
    'services/research/artifacts.py': 'bb3ee7610ad2c1608ef0d04f704f22594a87d32bf963097c9a8f35523e7116a0',
    'services/research/cli.py': 'e63180858eec2322950638d89e49a5f0640aba4fb5c65c8bcb76267352fcb1ab',
    'services/research/clock.py': 'ae2b31770b36eb9eee4f0e75af813ed59b4d29885857206e031174a3b6b4aac2',
    'services/research/configuration.py': '23cc46dc3671ad6bd0f2986321b869bb1d5517677a1133269e327c2c3d8fff9a',
    'services/research/contracts.py': '2afcc45ac413d43f66a727df5f0f468561fdeb3103f1839834eeed786f48a729',
    'services/research/costs.py': '60324b27356f8b3944d2fdb9b9188ba9f86e301297cbf6dbcebe3332f3eb8ad0',
    'services/research/datasets.py': 'f435d1ffbcc3a5632e61f420a9261c4e43a7163862f1d6e88f87d7d3f3479d49',
    'services/research/evaluation.py': '5b917293ee2f164ac8649b2532f265b809069be5d50b111f0b5282ffc2325eeb',
    'services/research/fingerprints.py': '467ae7769709ddd2cdd4f7e8282ac21cc7109658f28506317d5d4ad2ae84bed9',
    'services/research/identity.py': '0b87180da4c92defd78b08f6bd2f81931cd2453d5d36dd1644cfb531f48fb7af',
    'services/research/metrics.py': 'e08a7928c381fa9c7018db9c61d9eb4c7d341564b0cecf9751629dec047a0c29',
    'services/research/provenance.py': '5806835451b60e80084e99e072391f4b3a10af114b0aaa83ff93eb13ff2f3d86',
    'services/research/providers/__init__.py': '14558826fd47a23ea84e3bcf5566e5813b266bf86a3498feb99600204ebcf200',
    'services/research/providers/base.py': '6ef86a27f2df8aad3a9e8fdc73a5405009043b60a2d781bcd74eb72ead37d96a',
    'services/research/providers/mt5.py': '43b3492cf3b93250d022a2ac98b30c4efff526836baaed31ee5e1d0bb1f3cb15',
    'services/research/registry.py': '7ff1c940a079a9674da75cd44a58a29a4d5090a521ae669a8da0f895f93f2c11',
    'services/research/reporting.py': '6b38f15ea9fd179c05c5764e56fd15e6dc580d70b37a266624d869f430362e38',
    'services/research/runner.py': '80d4843016c9af28781c058485e8cda27cd864a541d22dc4db66d60a430bdb4b',
    'services/research/validation.py': '97ea51247adbe9a06272542d1be05034423c4144cce4812be187cdcdde694a78',
    'services/smart_money_automation/strategy_smt_divergence.py': 'c390c99bdd504ce297f0cd392f8d0ba2182448f8306d825295c4099d34a2b5ec',
    'services/storage/sqlite_store.py': '3203e7659652366816ad1c5d530b9712b12f5fe88661430ae19b0a49f3abe3b8',
    'services/strategy_factory.py': '785e6570da0567c170d8561dc0c0ffa7d4f8b58787038052b2f73f529e071985',
    'services/tp_calculator.py': 'd872ca80bebbbf9a805ab89c36a5d58a4ed8dbd20a01caa3bb19dcd4c53e5b34',
    'tests/research/cli_fixture.py': '42adc30d2f5ef532bfcd9785997c05bbd36d91ef6385502850c81a497cdd188b',
    'tests/research/cost_fixture.py': '5468c2e772cb3b99275abe036102251c5ea417e6d6f47ac6b14deeeab74a343a',
    'tests/research/evaluation_fixture.py': '91f76f341d3438ff06b47da03c5c05d88f138437b328a7e46509c180edd6ab07',
    'tests/research/helpers.py': 'ff58d35c1cefab4ee3e5398054796a696133e190588a2f1f6701a882d1f9a846',
    'tests/research/ict_fixture.py': 'ed02d9a1b65406e1bd0239151308b5e354dc32c13849482e55f3ffd3b6c46e87',
    'tests/research/resource_fixture.py': '0cdb541234f3d3df6d0f26135ded6f50130da787e9f6f4004c1e3380219c5688',
    'tests/research/runner_fixture.py': 'ff34994b856b92345b3e2c66564a867fd6331763d6e55c14f1311d68604259f5',
    'tests/research/test_acquisition.py': 'f27959efe23ab9d3d256f86caf8af79a2b3e69a126de16f9a22a6a14970ae0f7',
    'tests/research/test_archive.py': '01e5e29c6377169467feab05838bb953d51d23686db35e9683ab6c3e67592c56',
    'tests/research/test_artifacts.py': '89f1bf8d3f6bdb9d4c38f59e1d94cb50c2142cfb50b7c4f716b5d606f3a7a7bf',
    'tests/research/test_bootstrap.py': '9b4ecda098ce3c2287d602ea2f34ba6b09b04d74fc1c8840e0e2a7b2f245e4ba',
    'tests/research/test_cli.py': '46b7c647bd5632c404cc194f4a9a89d881b124700bc76fcf7771327f5e750257',
    'tests/research/test_clock.py': '4ec8b9ce359f418e5ae24646532a2d20956b07b2ed02580d3f8210e0448fa941',
    'tests/research/test_contracts.py': '0702465272515061bea6200ef3335ad3753be1722b80f356d4ea2b113e6cb7d5',
    'tests/research/test_cost_regimes.py': '62916e4b15c1b1f4dd749a9bc100f84511721ef7eb6671a396d24de37f206653',
    'tests/research/test_costs.py': '4c106995e3e9aaa0f17d27391f118d47a9ef2197ab533f58420a4386ad9260cc',
    'tests/research/test_coverage.py': '4a7bfaf1dc1dd61586132da0327e7ceac289126fcae6f422f56eaee1a9a8da9f',
    'tests/research/test_datasets.py': '30d4685d9095e0ad7c82652ee0b1a27a53d7d4499613bd1b36188e0f868d9c14',
    'tests/research/test_dst_adapter.py': '4b1dc902cdcc9c10c59c4d0870392605b5094b17a5eac8c5514380ea035a6f7e',
    'tests/research/test_end_to_end.py': '2981bbb003af6e56558adf8d6fab49c846523e86c13866b2e0301b174707e2c1',
    'tests/research/test_evaluation.py': '15eec42128787aaa87cb0f66a9778481f320915b05f6e0390893a7a28d8323db',
    'tests/research/test_execution_isolation.py': '96f31367ea95ea77a2a40eb525ffac916fc698aca57d9e12422d3dd381dc1ce2',
    'tests/research/test_extension_contract.py': '7fa4ce427f46a6b419b315c3dd9395f579947cc7d7f1133ebb6f08e4f2ded11b',
    'tests/research/test_fingerprints.py': 'd25a329df66e869ff8bcdeba616c1d91a06639a269f1f0678cedf2f2d2fb9333',
    'tests/research/test_ict_adapter.py': '7fe12e007374351ee853f8737178b05823bd2588e3df4e03ee2036acc682fde5',
    'tests/research/test_ict_normalization.py': '13cb8e5a772d5a1184386aba197bf5e27689eb8ba7e684dc56d2f91773d39345',
    'tests/research/test_ict_pure_replay.py': 'aabb9c0842cd7cc269006bddf4807686210813657791e73e2694b8df93747ff6',
    'tests/research/test_import_boundary.py': '45e29b68c124a0f32ecd830b8aa95e2613dfff398a72487606978d3d0066fc53',
    'tests/research/test_metrics.py': 'e1d595c8e6e9110dbc864b01a35893c86b2e213db20dea248688c31299a4104d',
    'tests/research/test_mt5_provider.py': '6436c092075444fb7ffd683bfde47d7e197e1d737df5946519cfc77e09e477c0',
    'tests/research/test_partitions.py': 'cc7ffe4961c2692868043beeef35b1582aae18f31238e177879ab61a98333f1e',
    'tests/research/test_quality_scopes.py': 'c08befd3f5fea45023a14e7ec385e2d8c17ce76b9232c9cb6c3f4883c56da67f',
    'tests/research/test_reporting.py': '41591e2db854c4e0a34e7902502399e6e1c4ea9537857fcf3519155c9b50241e',
    'tests/research/test_runner.py': '55058e8ef20910d8844bd788139e8152c077e351f9f3dcfc561fc9c7c82fc0dc',
    'tests/research/test_scheduling.py': '352b701738502a8aacae1614d849f66a04439524f535a2b7be9ccd07f82c749e',
    'tests/test_automation_plan_lifecycle.py': 'adeff0aa92a91c37c90f6cd42c48898f266343c5475229ba4671bcd1a0e5716a',
    'tests/test_dema_supertrend.py': '9c1502a4de1dd3eb6d7390022c09e9f60be8651fa27bf69e1e8269195ad81ddf',
    'tests/test_dema_supertrend_board.py': '439b9c1e555adb59082ebc306b32d804b2072657f16281fe17ac5fc5b64d545d',
    'tests/test_dema_supertrend_tracker.py': '78461b51f5ab04713766506811ddbde5b2025b37a21a12e70d6768d03978bb5c',
    'tests/test_drex_battery.py': 'd218c0098ad8f5cb3eb8785d34718e654c0bb1678102f1f162160b3d38536e84',
    'tests/test_fase2_pretrade_budget.py': '519c39791223747728c0b15b8b1c7a389cfe883921df8ca1f41fc72d692f758a',
    'tests/test_ict_ai_api.py': 'e1a6810a7ea4a45240b24e39e766cc04df38015c9ced528b6782c7a8ec57117c',
    'tests/test_ict_ai_reviewer.py': '864be4353d5c1be13803dcd4ddc122b0c4a75bd14411f4e44d668f554ccae0d3',
    'tests/test_ict_alert_worker.py': '852662ce5923a1e53ea91f1a09552f2720956ed19829e1ddda0aa3ac9694ca6e',
    'tests/test_ict_api.py': '3e8c2f7235952465c7c7a58d2a674b5775c5e72e776105fd5483c8686d858d73',
    'tests/test_ict_audit_delivery_regressions.py': '93b2d101d5584dddf0f23c24b8f10f6f73fa25ec91b33ca153b3a2f8cef49f03',
    'tests/test_ict_performance_api.py': '541abd8e12b628cb5aff2e915996d75d86dafa99821a698020322e697a306a01',
    'tests/test_ict_review_p1_regressions.py': '079443eeccef74756d314b4bffe4225c61dde9e24954673c2f572cdd4cfc4a1c',
    'tests/test_notification_deals_contract.py': 'bb7b2e6bda3e99a7f802708eeaf8120efa4f6bccc7ac5f56b43f65e4988f1555',
    'tests/test_server_side_tp.py': '2802908555533fd34106eec7e3da62f2bc8421accabde8ae39c53444671b2536',
    'tests/test_sqlite_store.py': '742ecc895ca88c1a6fc9e5787b8a341db5295f7ba32502c877424b63d5f5c2fc',
    'tests/test_tp_calculator_cash_sensitivity.py': 'be8539bf3b2f5ace4663255614395d839bf5750682dde69c9b25128e3bbe1266',
    'tests/test_tp_calculator_multi_asset.py': '64231d3c61b5065451c2a8e53c800b9a1eb22808ebfaaf88b69e5ed8c8d1fdca',
    'tests/test_trade_analytics_periods.py': 'c6d755a017e185dae365dbf8fb5425d1cfb7acf76bfb3fd9d29fc7fbf5dabbb9',
    'tests/test_trade_history_analytics.py': 'eb368253cf1df5666895bf5a7d43cd8cdb1f88ae741c18201b034b7ddf865a77',
}
for path, old in SUPERSEDE.items():
    assert man0.get(path) == old, f'supersede diverge do predecessor: {path}'
    assert sha(path) != old, f'listado como supersede mas não mudou: {path}'
for path, old in man0.items():
    if path not in SUPERSEDE:
        assert sha(path) == old, f'divergência fora da supersede: {path}'

# 3) manifesto novo: re-hash das 628 chaves (522 herdadas re-hasheadas + 89 do escopo do fixture + 17 de clausura)
man = {k: sha(k) for k in sorted(declared | novos)}  # declarado = man0 + rglob research/testes + explicitos (611) + clausura (17) = 628
# EOL: só as chaves do manifesto, ignorando vazios (w/none); base verificada do
# predecessor = bytes do working tree em CRLF (468/468 intactos só conferem nela).
eol = subprocess.run(['git','ls-files','--eol','--'] + sorted(man), capture_output=True, text=True).stdout
cobertos = [l for l in eol.splitlines() if 'w/none' not in l]
assert cobertos and all('w/crlf' in l for l in cobertos), 'EOL divergente nos arquivos cobertos: abortar'
out = {'approval_reference': '',  # preenchido SÓ no commit de assinatura dos donos
       'approved_patch_hashes': [], 'commit': HEAD, 'schema_version': 1,
       'predecessor_commit': base.get('commit') or base.get('target_head'),
       'review_range': f"{base.get('commit') or base.get('target_head')}..{HEAD}",
       'hash_basis': 'working-tree bytes (autocrlf=true, w/crlf; sem .gitattributes)',
       'source_manifest': man,
       'predecessor': 'docs/research/baselines/2026-12-03-integration-sources.json',
       'added_sources': sorted((declared | novos) - set(man0)), 'superseded_sources': sorted(SUPERSEDE)}
Path('docs/research/baselines/2026-12-10-integration-sources.json').write_text(
    json.dumps(out, indent=1, sort_keys=True) + '\n', encoding='utf-8')
added = sorted((declared | novos) - set(man0))
print('manifesto:', len(man), 'entradas | adicionadas vs predecessor:', len(added), '| supersede:', len(SUPERSEDE))
print('-- delta para revisão (54 superseded: path hash_antigo->hash_atual; 106 novas no manifesto) --')
for path in sorted(SUPERSEDE): print(f'  SUPERSEDE {path} {SUPERSEDE[path][:8]}->{man[path][:8]}')
for path in added: print(f'  NOVO {path} {man[path][:8]}')
PYEOF
git add -f docs/research/baselines/2026-12-10-integration-sources.json
# 4) check pós-geração (independente): re-hashar tudo e conferir
python -c "import json,hashlib; m=json.load(open('docs/research/baselines/2026-12-10-integration-sources.json'))['source_manifest']; bad=[k for k,v in m.items() if hashlib.sha256(open(k,'rb').read()).hexdigest()!=v]; assert not bad, bad; print('check OK:', len(m), 'entradas conferem')"
git commit -m "research(baseline): proposed additive manifest (unsigned, pending owner review)"
```

**Passo 2 (separado, só depois da revisão dos donos):** assinar e só então registrar o sha — porque a assinatura altera os bytes do manifesto, o sha registrado precisa ser o do arquivo **assinado**:

```bash
python - <<'PYEOF'
import hashlib, json, os, subprocess
from pathlib import Path
p = Path('docs/research/baselines/2026-12-10-integration-sources.json')
d = json.loads(p.read_text(encoding='utf-8'))
# assinar exatamente o que foi revisado: re-verificar TODOS os hashes antes de carimbar
for path, h in d['source_manifest'].items():
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == h, f'diverge desde a geracao: {path}'
ref = os.environ.get('APPROVAL_REFERENCE', '').strip(); by = os.environ.get('APPROVER', '').strip()
assert ref and by, 'defina APPROVAL_REFERENCE e APPROVER (identidade da aprovacao)'
d['approval_reference'] = ref
d['approval'] = {'status': 'approved', 'by': by,
                 'commit': subprocess.run(['git','rev-parse','HEAD'],capture_output=True,text=True).stdout.strip(),
                 'review_range': d['review_range']}
p.write_text(json.dumps(d, indent=1, sort_keys=True) + '\n', encoding='utf-8')
print('assinado apos re-verificacao de', len(d['source_manifest']), 'hashes')
PYEOF
git add docs/research/baselines/2026-12-10-integration-sources.json
git commit -m "research(baseline): sign additive manifest (owner approval)"   # o sha do passo seguinte é o DESTE commit
python - <<'PYEOF'
import csv, hashlib
from pathlib import Path
src = Path('docs/research/baselines/2026-12-10-integration-sources.json')
row = [str(src), src.stat().st_size, hashlib.sha256(src.read_bytes()).hexdigest()]
out = Path('docs/research/evidence/2026-12-10-integration-sources-sha256.csv')
new = not out.exists()
with out.open('a', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    if new: w.writerow(['path', 'bytes', 'sha256'])   # mesmo esquema do CSV de 02/12
    w.writerow(row)
PYEOF
git add docs/research/evidence/2026-12-10-integration-sources-sha256.csv
git commit -m "docs(research): record signed manifest sha (append-only)"
```

```python
# 2) fixture: união aditiva das chaves (tests/research/runner_fixture.py, após a linha 23)
additive = json.loads((ROOT/'docs/research/baselines/2026-12-10-integration-sources.json').read_text(encoding='utf-8'))
names.update(additive['source_manifest'])
```

### Condições do revisor incorporadas (verificado executando)

- **Contagem disjunta = 17** (a soma "18" contava duas vezes): VP core 5
  (`value_profile`, `vp_api`, `vp_observations`, `vp_runner`, `vp_metrics`)
  + teste VP 1 (`tests/test_ict_vp_storage.py`) + IA 3 (`ai/runtime`, `ict/ai_cohorts`,
  `ict/ai_command`) + backtest 3 (`backtest_adapters`, `backtest_contract`,
  `backtest_matrix`) + `context/shared_contract` 1 + `economics_policy` 1 +
  dst-shadow 2 (`dst_shadow_dashboard`, `dst_shadow_filters`) + store 1
  (`storage/dst_shadow_store`) = **17**. Recalculado sobre a árvore final.
  (17 = ausentes do escopo do *fixture*; contra o predecessor fim-de-cadeia
  são só **41** chaves novas — ver bullet da cadeia abaixo.)
  Nota de escopo: os 17 são os que faltavam **no escopo do fixture**; contra o
  predecessor são **106** chaves novas (17 de clausura + 39 `services/research/*`
  + 43 `tests/research/*` + 7 explícitos), e o manifesto passa a fixar o próprio
  pacote de research — necessário para o `capture_code` **em produção** rodar
  sobre a árvore integrada (as fontes declaradas incluem os módulos do próprio
  runner; os testes sempre os incluíram via rglob do fixture, a produção não).
  O delta impresso pelo gerador lista as 106, para os donos revisarem também
  `fingerprints.py`/`contracts.py` (o código do provador) antes de assinar.
- **Declarados também mudaram (contra o fim da cadeia):** dos 587 do
  predecessor `2026-12-03-integration-sources.json`, **118 mudaram** de
  conteúdo e **469 estão byte-idênticos**, 0 ausentes do nosso conjunto
  (sha256 conferido um a um; contra o manifesto de 01/12 seriam 54/468).
  Ou seja: a geração deve **re-hashar as 628 chaves** com os bytes atuais e
  listar os **118 superseded** (hash do predecessor -> atual) + **41 novos**
  como o delta re-aprovado; os 469 intactos funcionam como checksum de
  sanidade da geração (devem bater com o predecessor). Manter os hashes
  antigos dos 118 seria aprovar um código que não é o que está na árvore.
- **Predecessor é o fim da cadeia (522 -> 568 -> 570 -> 576 -> 587):**
  os manifestos aditivos de 02–03/12 são monotônicos (união = 587 = último);
  o pipeline offline G1–G5 já rodou com os pacotes de research declarados
  neles. Dos nossos 106 "novos vs. 01/12", **65 já constavam na cadeia** —
  e 64 deles **mudaram** desde o hash da cadeia: devem aparecer como
  *supersede* (sinal de "mudou desde a última aprovação", inclusive no código
  do provador), não como NOVO. Gerar contra 01/12 apagaria esse sinal.
  Por isso o script carrega o predecessor de `2026-12-03-integration-sources.json`
  (`source_hashes`, 587); o fixture de teste pode manter carregar 01/12 +
  o novo (a união cobre tudo, pois o novo é superset da cadeia), sem prejuízo.
- **Colisão de chaves falha, não escolhe:** o script de geração deve afirmar
  `novos ∩ herdados = ∅`; se um dia houver sobreposição, valores divergentes
  para a mesma chave devem **abortar** (no gerador e no loader), nunca resolver
  em silêncio — no fixture atual os valores são ignorados (re-hash ao vivo),
  então a guarda pertence à geração e ao manifesto, não ao teste.
- **SHA append-only:** o novo manifesto ganha seu sha registrado em arquivo de
  evidência **novo** (padrão `docs/research/evidence/*-sha256.csv`), sem tocar
  no CSV de 02/12 que pina o manifesto de 01/12.
- **Ordem:** gerar o manifesto **por último**, depois das correções dos itens
  2 e 4 (que alteram `dst_shadow_*`, `economics_policy`, `backtest_*` — todos
  dentro da clausura). Manifesto gerado antes nasce obsoleto.

- **Base dos hashes (EOL) verificada:** não há `.gitattributes`; nesta máquina
  `core.autocrlf=true` e os arquivos estão `i/lf w/crlf`. Dos 522 declarados,
  os 468 intactos conferem com o predecessor **somente** nos bytes do working
  tree (CRLF) — 0 conferem nos bytes LF do repo. A geração deve afirmar esse
  modo (`git ls-files --eol` = `w/crlf` nos arquivos cobertos) e registrar
  `hash_basis` no manifesto; numa máquina com checkout LF o mesmo commit
  produziria hashes diferentes. Normalizar via `.gitattributes` é decisão
  separada dos donos (re-hasha tudo, inclusive as 468 intactas).
- **Geração não é aprovação:** `approval_reference` é só uma string. Registrar
  `reviewed_range: 15bb796..HEAD` no manifesto e imprimir o delta (54 superseded
  + 17 novos) para revisão humana dos diffs **antes** de assinar a referência —
  é esse intervalo que os donos aprovam, não o ato de gerar.
- **Limites do cálculo de clausura:** o script usa privados
  (`_imports_and_resources`, `_local_paths`) e assume o índice `[0]` do retorno —
  frágil, mas quebra alto se a assinatura mudar (aceitável para ferramenta de
  geração única). E ele só vê imports **estáticos**: o `capture_code` também
  barra módulos locais já carregados em `sys.modules` (fingerprints.py:213-222),
  que a clausura estática pode não enxergar. O aceite real é a suíte ir de
  45F+3E a **0** rodando `capture_code` de verdade — se restar vermelho, iterar
  a clausura com a lista vinda das próprias mensagens de erro.

- **`hash_basis` precisa de consumidor:** gravar sem ler não protege nada.
  Proposta: `CodeBaseline` (dataclass frozen, `contracts.py:613-618`) ganha
  `hash_basis: str = ""` **com default no fim** (retrocompatível; baseline
  antigo sem o campo = base desconhecida) e o `capture_code` falha cedo com
  `ResearchError('incompatible_hash_basis', ...)` quando a base registrada
  divergir da detectada. Detecção pela **totalidade**, com a regra explícita
  por arquivo: ele só é `crlf` se **todas** as quebras forem `\r\n`; **misto**
  (CRLF e LF puro no mesmo arquivo) diverge de qualquer base registrada e
  falha; sem nenhuma quebra é **neutro** (passa em qualquer base). O
  `capture_code` já lê os bytes de todos os arquivos cobertos para hashear —
  a classificação roda nesse mesmo loop, arquivo a arquivo; amostra de um
  arquivo só não vale. O check pós-geração aplica a mesma regra no build.
- **Ordem e dono dessa peça:** mexer em `CodeBaseline`/`capture_code` altera
  `services/research/fingerprints.py` — código do próprio provador fail-closed.
  Essa mudança vem **antes** da geração do manifesto, junto com os itens 2 e 4,
  com assinatura dos donos do research e teste dedicado ao novo erro. Fato
  verificado: `fingerprints.py`/`contracts.py` **não** estão nos 522 do
  predecessor (entram no escopo via rglob do fixture: 39+43 arquivos), então
  editá-los não dispara o abort de supersede — eles são hasheados normalmente
  no manifesto novo. Já qualquer arquivo **dos 522** tocado depois da geração
  sem entrar na supersede aborta o gerador, que é o comportamento desejado.
- **`approval_reference` vazio não é baseline válido em produção:** a
  validação de run recusa referência vazia (`configuration.py:135`:
  `if not source_manifest or not approval_reference.strip(): _fail()`),
  então o manifesto não-assinado **não** roda em produção — o portão é real,
  não simbólico. Nos testes o fixture ignora o campo do JSON (hardcoda
  `'synthetic-test-scope-only'`), por isso o passo 1 pode existir antes da
  assinatura sem quebrar a suíte.
- **Assinatura separada da geração:** gerar (com `approval_reference` vazio e
  `review_range` pendente) → donos revisam os diffs dos 54+17 impressos pelo
  script → commit de assinatura preenche `approval_reference`/aprovador →
  só então o sha final entra no CSV append-only. Registrar o sha antes da
  assinatura pinaria bytes que a assinatura mesma altera.
- **Limite da clausura estática:** o cálculo usa privados
  (`_imports_and_resources`/`_local_paths`, índice `[0]`) — quebra alto se a
  assinatura mudar, aceitável para ferramenta de geração única; e só enxerga
  imports estáticos, enquanto o `capture_code` também barra módulos já
  carregados em `sys.modules`. O aceite continua sendo a suíte 45F+3E → 0.

### Alternativas rejeitadas

- **Editar `2026-12-01.json` no lugar:** `docs/research/evidence/2026-12-02-offline-metrics-sha256.csv:39`
  registra tamanho+sha256 desse arquivo; mutá-lo quebra a cadeia de evidência G1.
- **Imports preguiçosos/esconder os arquivos do scanner:** muda código de produção
  para caber no teste — inverte a prioridade (a prova é que deve valer para o código).
- **Aceitar os 45 vermelhos:** o pipeline offline (G1–G5) não executa mais sobre a
  árvore integrada; é exatamente o cenário que o fail-closed existe para bloquear.

### Verificação

```bash
python -m pytest tests/research/test_scheduling.py::test_undeclared_dynamic_resource_refuses_job_without_checkpoint -q  # era o caso mínimo
python -m pytest tests/research tests/test_research_dashboard.py -q    # 45F+3E -> 0
```

Risco se não fizer: research offline parado; risco se fizer errado: declarar
arquivo errado no escopo afrouxa a prova — por isso a lista deve vir do cálculo
de clausura (repetir o script acima), nunca manual.

---

## 2. Captura DST-shadow não ligada ao worker

### Sintoma

O subsistema shadow existe e seus testes unitários passam
(`services/dst_shadow_capture.py`, `dst_shadow_filters.py`, `dst_shadow_analysis.py`,
`dst_shadow_replay.py`, `dst_shadow_dashboard.py`, `services/storage/dst_shadow_store.py`,
`tests/test_dst_shadow_*.py`), mas **nada o alimenta em produção**: o gancho no
worker vivia no fluxo antigo de alertas DST, descartado como legado.

### Evidência (antes/depois)

Havia (branch `feature/dst-shadow-v1`, commit `cf912d8`, 2026-11-20), em
`_dema_supertrend_alerts`, ao redor de `self._dst_tracker.process_bars(...)`:

```python
shadow_before = None
if getattr(config, "DST_SHADOW_FILTERS_ENABLED", False):
    try:
        from services.dst_shadow_capture import checkpoint, capture_from_worker
        shadow_before = checkpoint(self._dst_tracker, symbol, tf)
    except Exception as exc:
        logger.warning("DST shadow checkpoint failed for %s (fail-open): %s", symbol, exc)
events = self._dst_tracker.process_bars(symbol, tf, sigs)
if shadow_before is not None:
    try:
        capture_from_worker(self, symbol=symbol, timeframe=tf, bars=bars, signals=sigs,
                            before=shadow_before, events=events)
    except Exception as exc:
        logger.warning("DST shadow capture failed for %s (fail-open): %s", symbol, exc)
```

Ficou o fluxo ledger durável (tronco `15bb796`, 2026-11-27 — posterior):
`services/ict/alert_worker.py:1365` define `intent_inputs(...)` e `:1392` chama
`self._dst_ledger().process_bars(symbol, tf, sigs, intent_factory=intent_inputs)`.
`_dst_ledger()` (`:1228`) retorna o mesmo `DemaSupertrendTracker` guardado em
`self._dst_tracker`, e `process_bars` (`services/dema_supertrend_tracker.py:254`)
retorna a lista de eventos `(kind, trade)` **mesmo com** `intent_factory` —
portanto o contrato que `capture_from_worker` consome continua existindo.

### Proposta

Reaplicar o gancho em volta da chamada ao ledger (mesmo espírito fail-open;
alertas/gate continuam sendo do fluxo ledger, o shadow só observa):

```python
                shadow_before = None
                if getattr(config, "DST_SHADOW_FILTERS_ENABLED", False):
                    try:
                        from services.dst_shadow_capture import checkpoint
                        shadow_before = checkpoint(self._dst_ledger(), symbol, tf)
                    except Exception as exc:  # estreito: nunca BaseException
                        self._dst_shadow_failures = getattr(self, "_dst_shadow_failures", 0) + 1
                        logger.warning("DST shadow checkpoint failed for %s (fail-open, count=%s): %s",
                                       symbol, self._dst_shadow_failures, exc)
                events = self._dst_ledger().process_bars(symbol, tf, sigs, intent_factory=intent_inputs)
                if shadow_before is not None:
                    try:
                        from services.dst_shadow_capture import capture_from_worker
                        capture_from_worker(self, symbol=symbol, timeframe=tf, bars=bars, signals=sigs,
                                            before=shadow_before, events=events)
                    except Exception as exc:  # estreito: nunca BaseException
                        self._dst_shadow_failures = getattr(self, "_dst_shadow_failures", 0) + 1
                        logger.warning("DST shadow capture failed for %s (fail-open, count=%s): %s",
                                       symbol, self._dst_shadow_failures, exc)
```

Detalhes que sustentam a compatibilidade: `checkpoint(tracker, symbol, timeframe)`
(`dst_shadow_capture.py:14`) faz `deepcopy` de `tracker.last_bar/open` — atributos
do tracker do ledger; `capture_from_worker(worker, ...)` (`:92`) usa
`worker._dst_tracker` e `worker.store`, ambos presentes; `tracker.annotate(trade_id, **fields)`
existe no tracker mantido. Flag desligada por padrão (`getattr(..., False)`) e
import dentro do `try` — desligado nem importa o módulo.

### Condições do revisor incorporadas

- **Captura estreita e observável:** o gancho do worker deve capturar apenas
  `Exception` (nunca `BaseException`/`CancelledError`), com `logger.warning` **e**
  contador (`self._dst_shadow_failures`) incrementado — falha de shadow nunca é
  silenciosa. Nota: `capture_from_worker` já captura `Exception` internamente
  (`dst_shadow_capture.py:122`); o `try` do worker é a segunda camada.
- **Paridade executada (não só leitura):** rodado sobre tracker real com sinais
  sintéticos que abrem trade — `process_bars` sem `intent_factory` e com
  `intent_factory` retornaram eventos **idênticos** (`opened dst-1`, mesmo
  entry/exit). Com `intent_factory` levantando `RuntimeError`, a exceção
  **propaga** para fora de `process_bars` — no worker, o `except` por símbolo
  (`alert_worker.py:1393`) a contém e a captura (que só roda após o retorno)
  é simplesmente pulada: eventos do ledger ficam intactos por construção.
- **Testes restaurados sem afrouxar asserts:** ao readaptar os testes do commit
  descartado (`39908d1`), a revisão deve diffar as linhas de `assert` contra o
  original — só o setup do helper (âncoras de tempo) pode mudar; contagens de
  alertas/trades/observações e decisões registradas devem ser as mesmas.

### Alternativas rejeitadas

- **Restaurar o fluxo inline antigo:** ele é anterior à auditoria de durabilidade
  (intents com write-ahead, retry idempotente) — voltar perderia essas garantias.
- **Ligar dentro do tracker:** `capture_from_worker` espera o worker (store/config);
  mover o gancho para dentro do tracker exigiria plumbar dependências novas.

### Verificação

Restaurar adaptados os testes de worker do dst (estão no commit `39908d1` do
lado descartado, para referência): habilitado grava observações com a decisão
esperada; desabilitado não cria arquivo nem importa o módulo; falha injetada
em qualquer ponto (`checkpoint/import/features/write/annotate`) não pula
alerta de fechamento nem de sinal. Depois:
`python -m pytest tests/test_ict_alert_worker.py tests/test_dst_shadow_capture.py -q`.

Risco se não fizer: o experimento shadow (filtro em modo sombra) morre silenciosamente.

---

## 3. `intent_inputs` e os stubs de warmup — RESOLVIDO na árvore final (não aplicar nada)

### Histórico medido (duas árvores, não misturar)

- **Árvore intermediária (pós-merge ict-ai, antes do forensic):** o
  `intent_inputs` mantido fazia `value["time"]` direto e o `signal_series`
  dessa árvore devolvia stubs **sem** `time` — medido: 398 de 702 sinais sem a
  chave (helper `bars(702)` de `tests/test_dst_shadow_filters.py`).
  Resultado: `KeyError: 'time'` engolido pelo `except` por símbolo.
- **Árvore final (`6d2eb86`):** as duas camadas mudaram — o `signal_series`
  mantido emite stubs **com** `time`
  (`services/dema_supertrend_indicators.py:241`:
  `return {"ready": False, "time": str(bars[i].get("time") or "")}`; medido:
  0 de 702 sem `time`) **e** o `intent_inputs` mantido tolera ausência
  (`services/ict/alert_worker.py:1365-1369`):

```python
                def intent_inputs(open_sig):
                    from services.dema_supertrend_indicators import dst_risk_context
                    open_time = str(open_sig.get("time") or "")
                    index = next(i for i, value in enumerate(sigs) if str(value.get("time") or "") == open_time)
                    prefix = [b for b in bars if str(b.get("time") or "") <= open_time]
                 ...
                self._dst_ledger().process_bars(symbol, tf, sigs, intent_factory=intent_inputs)   # :1392
```

Mutação executada em nível de linha: com o `signal_series` final, trocar
`.get("time")` por `["time"]` **não** falha (stubs têm `time`); com um stub
sintético sem `time` injetado à mão, o acesso direto levanta `KeyError` e o
`.get` não. Ou seja: a tolerância do `.get` só é pinável com stub injetado.

### Testes de guarda propostos (dois, com o caso de borda)

```python
def test_intent_inputs_tolerates_stub_without_time(monkeypatch):
    # 1) stub {"ready": False} SEM "time" injetado no início de sigs +
    #    open_sig real no fim: intent_inputs deve achar o índice do sinal
    #    real (não o do stub) e montar o prefixo causal correto.
    #    É este teste que falha sob a mutação .get -> [] (executado em
    #    nível de linha na investigação: com stub injetado, [] levanta
    #    KeyError e .get não).
    ...

def test_real_signal_series_stub_carries_time():
    sigs = signal_series(bars(702))
    assert all("time" in s for s in sigs)   # pina o formato do stub real atual
```

### Caso de borda a decidir pelos donos (com custo explícito)

Se o **sinal de abertura** não tiver `time`, `open_time` vira `""` e casa com
o primeiro stub sem `time` → índice errado em silêncio e prefixo vazio.
A tolerância atual protege os stubs na lista, **não** um `open_sig` inválido.
Duas saídas, com consequências diferentes que o teste deve afirmar
(incluindo o que acontece com os **outros eventos/trades do mesmo ciclo**):

- **Lançar** (`raise ValueError` em `intent_inputs`): a exceção sai de
  `process_bars` (paridade executada: factory que levanta **propaga**) e cai
  no `except` por símbolo do worker — o ciclo **daquele símbolo** é abortado
  (eventos posteriores dele no mesmo ciclo se perdem; demais símbolos seguem).
- **Pular só a intent:** exige que o tracker trate a exceção por sinal
  (mudança no tracker, não só no worker) — o ciclo continua, só aquela
  abertura não vira intent. Mais código, menos dano colateral.

Não aplicar nenhuma das duas sem a decisão registrada; o teste escolhido
precisa afirmar o destino dos outros eventos do ciclo, não só o do sinal ruim.

---

## 4. Guard de moeda G2 (economia verificada) não ligado no engine modular

### Sintoma

O engine mantido (modular) ainda faz a conversão aproximada antiga — taxas
hardcoded com aviso explícito de que "profits may be wrong":

```python
# services/backtest/engine.py:354-388 (resumo)
if profit_currency and profit_currency.upper() != "USD":
    ...
    fallback_rates = {'JPY': 1/150.0, 'EUR': 1.08, 'GBP': 1.27, ...}   # inventado
    currency_conversion = fallback_rates[profit_currency.upper()]
    logger.warning(f"  Using fallback rate for {profit_currency}: {currency_conversion:.6f}")
    tick_value = tick_value * currency_conversion
```

A decisão forense G2 (documento de 08/12, registrado em 09/12 — commit `313dfba`)
foi oposta: **recusar** o P/L quando a metadata econômica não está verificada
(fail-closed), em vez de estimar câmbio. Fatores hoje hardcoded no caminho
modular (`engine.py:373-380`, conferidos na árvore final): `JPY 1/150.0`,
`EUR 1.08`, `GBP 1.27`, `CHF 1.13`, `AUD 0.65`, `CAD 0.74` — aplicados sempre
que o par USD↔moeda-símbolo não resolve no MT5, com apenas um
`logger.warning`. **Inventário devido (antes de usar números antigos):** o bloco de conversão
aproximada é anterior à decisão G2 — nasceu em **2025-12-25**
(`git log -S fallback_rates -- services/backtest/engine.py` → `b5bfc17`).
Listar runs/matrizes/relatórios produzidos pelo engine (legado ou modular)
**desde 2025-12-25** em todo símbolo com moeda de lucro ≠ USD — não só os que
caíram no fallback: quando o par resolve no MT5 o engine também converte
(é a dupla conversão do caso verificado), e quando não resolve inventa a
taxa. Qualquer decisão ou evidência que tenha usado esses P/Ls (rankings,
cutoffs, seleções de estratégia) precisa ser marcada como aproximada ou
re-executada sob o guard. Sem essa lista, o defeito continua invisível nos
resultados já publicados.

### O que existe e o que foi descartado

Mantido e testado: `services/economics_policy.py` —

```python
class EconomicsPolicy:
    def resolve(self, symbol: str, server: str, account_currency: str) -> dict[str, Any]:
        # -> {"economics_version": "1", "economics_basis": "verified_metadata"|"blocked",
        #     "directional": bool, "evidence": ..., "economics_reason": ...}
def default_economics_policy() -> EconomicsPolicy:   # lê shared-contracts/mt5_economics.v1.json
```

e `services/backtest/profit.py` com seleção direcional
(`tick_value_profit` se lucro, `tick_value_loss` se prejuízo, com fallback).
Descartado com o engine legado: a fiação que chamava `resolve()` no início do
run e recusava/saneava (na versão antiga via campo `error` do resultado;
**atenção:** o `create_empty_result` e o `BacktestResult` modulares atuais
*não* têm esse campo — verificado nas assinaturas —, então a proposta abaixo
o estende retrocompativelmente, junto com o campo no modelo), mais os testes
`test_backtest_economics_policy.py`/`test_currency_guard.py` e o fixture
`tests/backtest/conftest.py` (recuperáveis dos commits forenses `84f12b3`/`0bc7903`).

### Proposta

No ponto de extração de `symbol_info` do engine modular (hoje em
`engine.py:338-390`, substituindo o bloco de conversão aproximada):

```python
            profit_currency = symbol_info.currency_profit
            account_info = mt5.account_info()
            account_currency = getattr(account_info, "currency", None)
            account_server = getattr(account_info, "server", None)
            economics = self.economics_policy.resolve(
                symbol=symbol, server=account_server, account_currency=account_currency)
            if economics.get("economics_basis") != "verified_metadata":
                return create_empty_result(
                    symbol, timeframe, user_start_date, user_end_date,
                    error_code="ECONOMICS_BLOCKED",
                    error=(f"Unverified economics for '{symbol}': "
                           f"{economics.get('economics_reason', 'blocked')} "
                           f"(currency_profit={profit_currency!r}, "
                           f"account_currency={account_currency!r}). P&L is refused."),
                )
            tick_value_profit = getattr(symbol_info, "trade_tick_value_profit", None)
            tick_value_loss = getattr(symbol_info, "trade_tick_value_loss", None)
            if economics.get("directional") and (
                    tick_value_profit is None or tick_value_profit <= 0
                    or tick_value_loss is None or tick_value_loss <= 0):
                return create_empty_result(
                    symbol, timeframe, user_start_date, user_end_date,
                    error_code="ECONOMICS_BLOCKED",
                    error=f"Directional tick values are required for '{symbol}'.",
                )
            if tick_value_profit is None or tick_value_profit <= 0:
                tick_value_profit = tick_value
            if tick_value_loss is None or tick_value_loss <= 0:
                tick_value_loss = tick_value
```

E repassar os direcionais onde o P/L é calculado no engine modular — hoje
`_close_trade(...)`, `_record_bar_close(...)` e `_update_intrabar_adverse(...)`
chamam `calculate_trade_profit` **sem** `tick_value_profit/loss`, caindo no
fallback `tick_value` (símbolo direcional JPY com `profit=12.0/loss=20.0` deve
fechar prejuízo em `-10.0`, caso do teste descartado): adicionar os dois
parâmetros à assinatura de `_close_trade` (default `None`) e os kwargs nas
chamadas fecha o circuito mantendo compatibilidade com chamadores antigos.

**Vocabulário único de falha (decisão desta proposta) — com a premissa corrigida:**
o tipo de retorno do engine **já é misto hoje**: o caminho
`SYMBOL_INFO_UNAVAILABLE` (`engine.py:403-408`, verificado na árvore final)
retorna o envelope dict de `failed_run` (`services/backtest_contract.py`,
`status="failed"`) do meio de um método anotado `-> BacktestResult`, enquanto
os demais caminhos devolvem `BacktestResult`. Portanto não se trata de
"não misturar" — trata-se de **unificar**: o guard usa
`create_empty_result(..., error_code=..., error=msg)` estendido
(parâmetros opcionais retrocompatíveis, **estruturados** — o código separado
da mensagem, como no envelope `failed_run {code, message}`) sobre um
`BacktestResult` que ganha os campos `error_code`/`error`
e **o mesmo commit migra o call site `SYMBOL_INFO_UNAVAILABLE` para o mesmo
mecanismo** (ele passa a `create_empty_result(error_code="SYMBOL_INFO_UNAVAILABLE", ...)`),
acabando com o tipo misto em vez de somar mais um desvio. A fachada traduz
`error_code`/`error` de volta ao envelope de API
`failed_run {status, error:{code,message}}` — com teste afirmando que o
envelope devolvido para o caso bloqueado tem **o mesmo formato** do que o
`SYMBOL_INFO_UNAVAILABLE` devolvia antes da migração.
`failed_run` continua existindo como envelope da camada API/fachada; ele só
não é mais retornado pelo engine. **Atomicidade obrigatória:** guard +
exclusão de células com `error` de médias/rankings em `backtest_matrix.py`
(hoje o arquivo não referencia `error`/`failed`/`status` — grep vazio) vão
**na mesma mudança**, com teste de agregação N×M cobrindo célula bloqueada
fora de médias/rankings e demais células intactas. Só o guard, sem a
exclusão, faria runs bloqueados entrarem como zero trades nas médias.
A falha é **por run/símbolo** (retorna resultado, não levanta).
**Carimbo da estratégia:** o `BacktestResult` não carrega estratégia em
nenhuma versão (grep no modelo: vazio) — quem identifica a célula é o
envelope: a matriz agrupa por `run.get("strategy")`
(`services/backtest_matrix.py:21`), carimbo que a camada fachada/adapters
preenche a partir do objeto `strategy` do run (o engine recebe esse objeto
em `facade.py`/`engine.run`). Ao migrar o call site
`SYMBOL_INFO_UNAVAILABLE`, o carimbo precisa ser preservado **nessa camada**
— e o teste de agregação exigido acima deve afirmar uma célula bloqueada
atribuída à estratégia certa, não uma célula órfã/sem estratégia.

**Snapshot cambial (semântica temporal honesta):** os valores de
`symbol_info` são um retrato do início do run —.tick values e câmbio de
**hoje** aplicados a uma janela histórica (e o mesmo backtest repetido outro
dia diverge, porque o regime de tick-value/câmbio do ativo muda). Não é
look-ahead no sentido de usar barras futuras, mas é anacronismo de metadata.
Gravar no envelope do run: `economics_snapshot = {symbol, server,
account_currency, profit_currency, tick_value, tick_value_profit,
tick_value_loss, directional, source="symbol_info@run_start", captured_at}`
e documentar que P/L em moeda da conta fora de `verified_metadata` é
**aproximado por construção** — mais um motivo para o fail-closed quando a
metadata não está verificada no contrato versionado.

**RED em duas etapas (executado, engine modular atual):**
*Estágio 0 (como está):* **10F/4P** — 9× `AttributeError: 'BacktestResult'
object has no attribute 'error'` (o modelo modular não tem o campo; isso
**não** prova ausência do guard, só a do campo — e mascara os asserts
seguintes, inclusive nos casos de sucesso) e 1× `KeyError:
'economics_version'` no relatório.
*Estágio A (só o campo `error`, via shim em scratch, zero mudança de
comportamento):* **9F/5P**. `test_same_usd_currency_does_not_convert`
**passa** — para USD a identidade (sem conversão) está intacta.
Classificação das 9 restantes:
`unverified_blocked`, `directional_requires_both`,
`foreign_rejected`, `missing_account`, `zero_tick` — *guard ausente*
(esperavam rejeição; o engine prossegue);
`verified_foreign` — *dupla conversão*: a metadata verificada já entrega
tick values na moeda da conta, e o bloco modular multiplica de novo por um
`currency_conversion` inventado (fallback `1/150` etc.) — o teste espera
sem lookup FX e `-5.0` exatos;
`same_jpy` — **quebra de identidade real**: o engine assume conta em USD
hardcoded e aplica `JPY→USD` mesmo com conta em JPY;
`directional_uses_loss` (-10.0 esperado) — *sem repasse direcional*
(fallback `tick_value` no lugar de loss=20);
`result_report` — *chaves econômicas ausentes no reporting* (independe do guard).
*Estágio B (proposta completa: guard + repasse + matriz):* todas devem
ficar verdes — é o critério de aceite, a executar pelos donos (não executado
aqui porque seria alteração de código). Nenhum assert restaurado pressupõe
série temporal de câmbio (conferido nos dois arquivos).

Rejeitada: manter as taxas hardcoded (viola a decisão G2); ligar o guard só na
fachada (quem chama `engine.run` direto escapa — a recusa tem de ser fail-closed
no ponto de cálculo).

### Condições do revisor incorporadas

- **Varredura de literais executada:** no caminho modular
  (`services/backtest/`, `backtest_contract.py`, `backtest_matrix.py`,
  `economics_policy.py`, `tp_calculator.py`) o único foco de taxas inventadas
  é o bloco do engine acima (`fallback_rates` em `engine.py:373-388`);
  adapters/matrix não contêm literais de câmbio.
- **`failed_run` não improvisado:** como o `create_empty_result` modular não
  aceita `error=` (verificado na assinatura), a proposta é estendê-lo com
  parâmetro **opcional retrocompatível** `error: Optional[str] = None` —
  um único tipo de resultado para persistência/matriz/UI, onde `error`
  presente distingue "falha de run" de "zero trades legítimo" (a spec G3 já
  separa `Error = run failed` de `empty_run = status succeeded`). O guard
  retorna esse resultado por run/símbolo (não levanta exceção): numa matriz
  N×M a célula falha isolada e as demais continuam — nunca derruba o lote.
- **Direcional definido:** o valor direcional é o do `symbol_info` no início
  do run — um **snapshot** (semântica e registro no envelope na proposta
  acima); o lado profit/loss vem do próprio MT5
  (`trade_tick_value_profit/loss`), coerente com a direção, e a **mesma**
  função (`calculate_trade_profit`) e a **mesma** fonte servem fechamento e
  MTM. Teste de reconciliação que cobre: fechar exatamente no preço do MTM
  do último bar deve reproduzir o unrealized marcado (mesmo número).
  Pares sem metadata verificada no contrato de economia → `blocked`
  (fail-closed), nunca conversão estimada.
- **Evidência RED em duas etapas** (estágio 0 e estágio A executados em
  scratch, sem tocar no repo; estágio B é o critério de aceite da correção):
  ver tabela na proposta acima. Ponto central: as 9 falhas por campo ausente
  não provam ausência do guard — o estágio A separa o que é campo (resolvido
  com o campo) do que é comportamento (guard/repasse/matriz).

**Resultados persistidos antigos:** runs gravados antes desta mudança não têm
`economics_version`/`economics_snapshot` — não dá para preenchê-los retroativamente
com honestidade (o snapshot cambial da época não foi registrado). Regra proposta:
ausência desses campos ⇒ tratar como `legacy_unverified` na leitura
(matriz/UI os excluem de médias/rankings verificados, com marca visível),
nunca assumir verified silenciosamente. Re-run é a única forma de obter
snapshot para esses runs.

### Verificação

Restaurar `tests/backtest/conftest.py` + os dois arquivos de teste do guard e
rodar `python -m pytest tests/backtest/ -q` — incluindo o caso direcional
acima e o caso `blocked` (erro estruturado, zero trades, sem P/L inventado).

Risco se não fizer: backtest em símbolo fora da moeda da conta publica lucro
em moeda errada com aparência de precisão — exatamente o incidente que o G2
foi desenhado para impedir.

---

## 5. Teste ambiental: `test_reviewer_uses_actual_drex_version`

### Sintoma

```
tests/test_ict_ai_cohorts.py:138: KeyError: 'prompt_version'
result = {'idea_id': ..., 'status': 'not_configured',
          'error': 'the selected model provider is not configured'}
```

### Causa raiz

O teste (`tests/test_ict_ai_cohorts.py:128-138`) mocka só
`drex_adapter.review_idea` e espera que `AiReviewer` rotule a resposta com
`prompt_version == "drex-ict-battery-v1"`. Mas `services/ict/ai_reviewer.py:379-382`
checa configuração de provider **antes** do roteamento drex (`:396`):

```python
arm_key, arm_base = settings.provider_for(arm)
if not arm_key and not self._fallback_ready(arm):
    return {"idea_id": idea_id, "status": "not_configured",
            "error": "the selected model provider is not configured"}
```

Em worktree limpo não há `.env.ai` (chave real), então o retorno é o erro acima,
sem `prompt_version`. No worktree principal do autor havia `.env.ai` e o teste
passava. É a mesma classe das 5 falhas ambientais de baseline já conhecidas —
que o merge do ict-ai resolveu *nos testes dele* com o fixture abaixo.

### Propostas

**(A) Teste — espelhar o fixture irmão** (`tests/test_ict_ai_api.py:23-24` já faz
exatamente isto; é o padrão estabelecido no repo):

```python
# o braço drex usa o provedor 4 (settings.py:65-68) — NÃO o api_key/AI3 do
# fixture irmão. A forma hermética é a variável do provedor 4:
monkeypatch.setenv("METATRADER_DASH_AI4_API_KEY", "sk-test")
# forma final executada em processo limpo (sem a variável no shell, sem
# .env.ai no worktree): PASSA — o _env lê os.environ a cada chamada
# (settings.py:122-129; o cache é só do arquivo .env.ai e o ambiente tem
# precedência), então setenv no corpo do teste surte efeito. Sem skip.
```

**(B) Produção — drex não precisa de provider LLM:** pular a checagem das
linhas 379–382 para arms `drex-*` (o caminho em `:396-400` usa
`drex_adapter` + `runtime.using_store`, sem chave de provedor). É melhoria de
comportamento real (drex deveria funcionar sem LLM configurado), mas muda
semântica de dispatch — merece decisão própria dos donos, não correção oportunista.

Recomendação: **A agora** (teste hermético, zero risco); **B como mudança
separada revisada**, com teste novo afirmando drex sem provider configurado.

### Verificação

`python -m pytest tests/test_ict_ai_cohorts.py::test_reviewer_uses_actual_drex_version -q`
em worktree limpo, sem `.env.ai` → passa; e garantir que o mock continua
impedindo qualquer chamada de rede real.

---

### Condições do revisor incorporadas

- **A ordem é provável bug, não intenção:** o gate `not_configured`
  (`ai_reviewer.py:379-382`) foi introduzido em 2026-10-27 (`a5522bf`);
  o roteamento drex só chegou em 2026-11-05 (`c400cc9`) / 2026-11-17
  (`2fbb115`) **depois** do gate, sem isenção para o braço drex. Quem
  confirmou isso foram as datas, não leitura de intenção — os donos devem
  confirmar; se for bug (provável), a proposta A mascara o problema em vez
  de corrigi-lo.
- **A hermético de verdade:** o braço `drex-*` resolve para o provedor 4
  (`settings.py:65-68`, `METATRADER_DASH_AI4_API_KEY`) — o monkeypatch do
  fixture irmão (`settings.api_key`, AI3) **não** destrava o braço drex.
  Executado nas duas condições: sem a variável → falha `not_configured`;
  com `METATRADER_DASH_AI4_API_KEY` dummy no ambiente → passa. A forma
  hermética é `monkeypatch.setenv("METATRADER_DASH_AI4_API_KEY", "sk-test")`
  no teste (independe de nome de função interna e de `.env.ai`).
- **Sem skip:** coerente com o relatório de reconciliação — nada de
  `skipif` por ausência de chave. **B fica como pendência explícita com dono**
  (donos do `AiReviewer`/ICT-AI): isentar arms `drex-*` do gate de provider,
  com teste próprio afirmando drex funcionando sem nenhuma chave LLM.

---

## Fotografia da suíte na branch integrada (commit `6d2eb86`)

Contagem por chunk (escopos por diretório), para comparação futura —
não substitui a baseline do step0, é uma fotografia nova:

| Chunk | Resultado |
|---|---|
| top-level a–d | 540 passed + 2F (DST timeframe; verdes após o flip do dema, verificado no gate da R5) |
| top-level e–o | 1012 passed + 1F ambiental (item 5) |
| top-level p–z | 340 passed + 1F fingerprint (dashboard) |
| tests/research (exc. end_to_end) | 786 passed + 36F/3E fingerprint (após descarte do teste de risco-zero legado) |
| tests/research/test_end_to_end.py | 7 passed + 8F fingerprint |
| tests/backtest (gate R5) | 57 passed (inclui economics puros e market-close) |
| JS (`node --test tests/*.test.mjs` + presentation) | 105/105 |
| `vite build` | OK |

Aritmética, sem registrar soma como medição: os chunks somam
540 + 1012 + 340 + 786 + 7 = **2685 passed** como executados (contra
45F+3E fingerprint + 1F ambiental), medidos em estados diferentes — o
chunk a–d rodou **antes** do flip do dema (suas 2 falhas ficaram verdes
depois, no gate da R5). O gate `tests/backtest` da R5 (57 passed) tem
escopo misto e sobrepõe arquivos top-level de economics já contados nos
chunks; somar 2685 + 57 = 2742 mistura estados e escopos, então **não**
é registrado como fotografia. A rodada completa final, num commit só,
é a fotografia válida — registrar o resultado dela com o commit, sem
sobrescrever a baseline do step0 (1401P/5F). Os testes restaurados
(itens 2/3/4) mudam a contagem de novo.

Total de falhas residuais ativas: **45F+3E fingerprint (item 1) + 1F ambiental
(item 5)**. Itens 2 e 4 não têm teste vermelho hoje porque os testes que os
exercitavam foram descartados com o legado — restaurá-los é parte das propostas.

---



**Complemento (condição do revisor):** B só é bug-fix se o braço drex **não**
chama o provider a jusante. O teste próprio do B deve provar isso: drex com
`provider_for` vazio retorna `valid` com `prompt_version` da bateria e
**zero** chamadas de rede/provider (transport mockado e contador de chamadas
zerado) — sem essa prova, B é mudança de comportamento não justificada.
## Encerramento

Nenhum destes itens bloqueia o merge em si: a branch integrada está verde em
tudo exceto os 45+3 de fingerprint (item 1) e este 1 ambiental (item 5) — e
os itens 2 e 4 são lacunas de fiação herdadas do código mantido, não
regressões do merge (o item 3, que era um bug real no estado intermediário,
já estava corrigido na árvore final pelo merge forense). Sequência segura:
**código** (4 G2, depois 2 shadow) → **testes** restaurados/adaptados
(vermelhos antes, verdes depois — evidência do item 4 já executada) →
**manifesto + sha append-only** (item 1, por último no código) → **suíte
completa + build** como nova fotografia. Os testes restaurados mudam a
contagem: o resultado final **não** será comparável à baseline antiga
(1401 passed/5 failed no step0) — registrar a nova fotografia com o commit
correspondente, sem sobrescrever a baseline atual. Para cada item: o teste
do sintoma com o código real primeiro (nunca com dublês que escondam o
caminho defeituoso), correção mínima, suíte do subsistema verde.

---

# ADDENDUM DE HARDENING — 2026-12-10

Este addendum corrige por referência o estado editorial do relatório, sem
reescrever a investigação original nem transformar propostas históricas em
aceites. Em caso de divergência temporal, valem o HEAD, a execução e a clausura
explicitamente identificados abaixo.

## A. HEAD e contagens: fotografia histórica versus baseline atual

A abertura e a fotografia por chunks associadas a `6d2eb86` (264 commits à
frente de `main`, 2685 passes somados de chunks e **45F+3E de research + 1F
Drex**) permanecem registros históricos. Elas não descrevem uma execução única
no HEAD de hardening.

A baseline atual está congelada em
`6b6f1f70e618e4beba17555a7a08e230641c8635`, **274 commits** à frente da mesma
`main` `a5522bf2d822446794557000a304f5dfb9d57d1e`. O comando único
`py -3.14 -m pytest -q -m "not live_provider"` produziu:

```text
46 failed, 2723 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors in 1220.88s
```

Portanto, a baseline atual é **46F+3E**: **45F de research + 1F Drex**, além
de **3E de fixtures research**. Não são 46 falhas de fingerprint. A evidência e
os nodeids estão em `2026-12-10-consolidation-hardening-baseline.md` e no seu
sumário. O gate posterior de DST tornou o caso Drex verde e sua suíte ampliada
registrou 45F+3E, mas isso ocorreu na worktree combinada e não substitui a
fotografia commitada acima nem autoriza declarar a integração verde. A formulação
do encerramento original que sugere uma branch verde fora das exceções conhecidas
também pertence somente à reconstrução por chunks: não houve suíte única verde
naquele registro e ela não tem efeito sobre o gate final.

## B. Deltas: 522/468/54/106 não é 587/469/118/41

Os dois pares de números respondem a comparações diferentes:

| Referência de comparação | Herdados idênticos | Herdados substituídos | Novos | Total da clausura de referência |
|---|---:|---:|---:|---:|
| `2026-12-01.json` — 522 entradas | 468 | 54 | 106 | 628 |
| `2026-12-03-integration-sources.json` — predecessor aditivo de 587 entradas | 469 | 118 | 41 | 628 |

Assim, **54+468=522** e **118+469=587**; não se pode somar os 106 novos contra
01/12 ao predecessor de 587, nem apresentar os 54 substituídos como o delta
contra 03/12. Dos 106 caminhos novos relativos a 01/12, 65 já pertencem à cadeia
aditiva. O manifesto de proposta deve preservar `2026-12-01.json` e o
predecessor, re-hashear a clausura inteira e registrar o delta contra as 587
entradas do fim da cadeia.

Esses **41/118/469/628** foram recalculados sobre a fotografia commitada
`6b6f1f7` e corrigem a mistura editorial do exemplo histórico acima; não são uma
lista manual nem uma cota a preservar artificialmente. Novas fontes introduzidas
pelo próprio hardening entram na clausura. Por isso a proposta sobre o commit
final deve recalcular e prevalecer sobre esses números de referência se houver
divergência, sem esconder dependências para forçar 41/628. O gerador aditivo
está em `scripts/build_research_baseline.py`; a proposta real continua
condicionada à árvore final limpa e commitada.

## C. Aceite DST-shadow vigente

O aceite não é mais apenas a proposta de restaurar testes antigos. O gate
integrado documentado em `2026-12-10-dst-shadow-remediation.md` executou **83
testes verdes** e verificou no worker real, com fixtures offline:

- abertura e fechamento chegam ao banco shadow separado;
- o fechamento continua sem feed/toast e é registrado como
  `suppressed/dst_closed_alerts_disabled`, enquanto a abertura preserva seu alerta;
- falha injetada na captura não altera ledger, alertas ou retry;
- captura desabilitada não faz I/O shadow, manifesto inválido não quebra o ciclo
  e o retry não duplica eventos por identidade;
- os guards de warmup e `open_sig` sem `time` não chamam provider para o evento
  inactionable nem impedem o símbolo válido seguinte.

Esse é aceite local do subsistema, não aceite live, ativação do shadow ou
enforcement de filtros. `DST_SHADOW_FILTERS_ENABLED` continua `false` por
padrão. As 45F+3E de research restantes não foram omitidas por esse gate.

## D. A proposta Drex B está refutada pelo adaptador real

A antiga proposta **B** — simplesmente isentar arms `drex-*` do gate de provider
em `AiReviewer` — não pode sustentar a afirmação “Drex não precisa de provider
LLM”. O próprio `services/ai/drex_adapter.py::review_idea` lê
`settings.api_key_4()` e retorna `error:not_configured` quando ela está ausente
(linhas 384–387); no caminho configurado, chama `_systemone` (linha 411), que
faz o POST por `urllib.request.urlopen` (linha 238). Remover somente o gate do
reviewer, portanto, não produziria uma revisão válida nem zero chamadas de
rede/provider.

Fica corrigida somente a alternativa **A**, de higiene do teste:
`METATRADER_DASH_AI4_API_KEY=sk-test` via `monkeypatch`, com
`drex_adapter.review_idea` mockado, sem `.env.ai`, rede ou skip. O gate de
produção não foi removido e nenhuma mudança de dispatch Drex foi aplicada.

## E. Geração não é aprovação

A proposta gerada deve conter o SHA real do código commitado,
`review_range=15bb796..<SHA real>`, `hash_basis` detectado e deltas recalculados,
mantendo `approval_reference=""` e estado `proposed`. `configuration.py`
continua rejeitando referência vazia para runs de produção. Nenhum manifesto
final, assinatura ou evidência append-only é criado sobre working tree suja;
revisão humana dos deltas e commit de assinatura separado permanecem gates
explícitos.

## F. Resultados posteriores e RED→GREEN

Reconciliação complementar em 2026-12-12: a execução completa mais recente
disponível foi feita depois das remediações G2, DST e Research Tasks 1–4, com
`py -3.14 -m pytest -q`:

```text
45 failed, 2777 passed, 5 skipped, 110 warnings, 3 errors in 1387.94s (0:23:07)
```

Os 48 nodeids não verdes são exatamente os 45F+3E research da baseline depois
de retirar somente o caso Drex corrigido; não houve falha nova nem desaparecimento
indevido. Como essa rodada não usou `-m "not live_provider"`, seus totais de
passes/skips não são diretamente comparáveis aos da baseline 46F+3E. Ela também
antecede o follow-up que bloqueou fontes ignoradas ausentes de HEAD; esse
follow-up teve gates focados próprios. Portanto, a **suíte global não está verde**
e ainda falta uma fotografia completa do estado final.

| Frente | RED observado | GREEN posterior verificado | Limite da evidência |
|---|---|---|---|
| G2/economia | Regressões novas reproduziram ausência de campos/guard, propagação direcional, falha tipada, exclusão na matriz e classificação do inventário | Gate integrado **85 passed**; classificador/inventário **31 passed** | Offline; inventário real indisponível nesta worktree, não universo zero |
| DST/intents/Drex | Intents: **2 failed, 1 passed**; Drex sem a chave fictícia: `KeyError: prompt_version`, **1 failed** | Intents **3 passed**; Drex **1 passed** e cohorts **26 passed**; gate integrado **83 passed** | Fakes/mocks, shadow desligado por default; o RED Drex foi controlado porque a linha já existia na entrada da Task 4 |
| Research Tasks 1–4 | Módulos/campo/consumidor/helper/gerador ausentes e falhas `DID NOT RAISE`; a união ponta a ponta manteve 8F de escopo esperadas | `test_hash_basis.py` **14 passed**; fingerprints/contracts **63 passed, 1 skipped**; combinado **77 passed, 1 skipped** | As 45F+3E de escopo continuam; nenhuma proposta real ou aprovação foi criada |
| Documentação Tasks 1–2 | Template: **18 contratos violados**; documentos: **12 grupos violados** | Checkers de template e documentos PASS; **111 passed** nos testes focados dos comportamentos documentados | Não substituem suíte completa, Node, build ou aceite operacional |

Os comandos, horários relativos das execuções e demais REDs por task estão nos
relatórios SDD dos subprojetos e na evidência aditiva
`2026-12-10-consolidation-hardening-verification.md`. Um gate verde de subsistema
não é promovido retroativamente a suíte verde da integração.

## G. Clausura preliminar da worktree pós-hardening

Os valores 41/628 da seção B pertencem ao HEAD commitado de referência:
**118 substituídos + 41 novos + 469 idênticos = 628**. Uma reconstrução
read-only posterior, já incluindo as novas fontes de hardening, mediu contra o
predecessor de 587 entradas:

```text
46 novos + 118 substituídos + 469 idênticos = 633
111 novos + 54 substituídos + 468 idênticos = 633  # contra 01/12
hash_basis=mixed; mixed_within_file=[]
```

Os cinco caminhos adicionais na clausura que explicam 628→633 são
`scripts/build_research_baseline.py`, `services/dst_shadow_capture.py`,
`services/research/baseline_manifest.py`, `services/research/hash_basis.py` e
`tests/research/test_hash_basis.py`. Essa é uma leitura preliminar da worktree,
não um manifesto nem uma aprovação. O gerador deve recalcular clausura, deltas e
base EOL no commit final limpo; 41/628 e 46/633 não podem ser tratados como cotas.

## H. Limites restantes

- `docs/research/baselines/2026-12-10-integration-sources.json` e o registro de
  aprovação research continuam ausentes. A árvore está suja e nenhum commit de
  código ou assinatura foi autorizado; produção e merge permanecem bloqueados.
- A clausura dinâmica ainda precisa ser exercida pela suíte research após a
  proposta final. O scanner estático e seus helpers privados não provam, sozinhos,
  todas as dependências carregadas em `sys.modules`.
- G2 não consultou bancos de produção e não encontrou fontes históricas na
  worktree; DST/Drex não usaram MT5, provider, rede ou ordens. Não houve aceite
  MT5/browser/providers/Value Profile nem ativação de enforcement.
- Node e build têm somente a fotografia histórica do pure-merge neste relatório.
  Seus gates finais, a suíte completa com o marker oficial, os checks documentais
  finais e a revisão independente de toda a integração continuam pendentes.
