"""Offline G5 preparation rejects malformed inputs before producing a receipt."""
import hashlib
import importlib
from pathlib import Path

import pytest

from services.research.contracts import ResearchError, canonical_json, to_jsonable
from .cli_fixture import config

ROOT = Path(__file__).resolve().parents[2]


def _valid_config_files(
    tmp_path, *, acquisition_changes=None, acquisition_spec_changes=None,
    omit_wrapper_fields=(), **wrapper_changes,
):
    tmp_path.mkdir(parents=True, exist_ok=True)
    configuration = importlib.import_module('services.research.configuration')
    example = configuration.load_config(ROOT/'docs/research/examples/acquire.toml', kind='acquire')
    spec = to_jsonable(example['spec'])
    spec['terminal'] = {
        'executable': str(tmp_path/'missing-terminal'/'terminal64.exe'),
        'expected_data_directory': str(tmp_path/'missing-research-data'),
        'forbidden_executables': [str(tmp_path/'operations'/'terminal64.exe')],
        'forbidden_data_directories': [str(tmp_path/'operations-data')],
        'exclusive_research_ack': True,
        'policy_exception_reference': 'POLICY-EXCEPTION-2026',
        'provisioning_approval_reference': 'PROVISIONING-2026',
    }
    spec['terminal'].update(acquisition_changes or {})
    spec.update(acquisition_spec_changes or {})
    acquire_path = config(
        tmp_path/'acquire.toml', schema_version=1,
        root=str(tmp_path/'research'), archive=str(tmp_path/'research'/'archive.sqlite'),
        spec=spec,
    )
    wrapper = {
        'schema_version': 1,
        'acquire_config': 'acquire.toml',
        'g4_acceptance_reference': 'G4-ACCEPTANCE-2026',
        'human_approval_reference': 'G5-HUMAN-REVIEW-2026',
        'clock_mode': 'native_input_parity',
        'cost_mode': 'gross_only',
        'split_id': 'SPLIT-2026',
        'baseline_id': 'BASELINE-2026',
        'memory_budget_mb': 512,
        'workers': 1,
    }
    wrapper.update(wrapper_changes)
    for field in omit_wrapper_fields:
        wrapper.pop(field, None)
    wrapper_path = config(tmp_path/'g5.toml', **wrapper)
    return wrapper_path, acquire_path, wrapper


def _load_inputs(path):
    module = importlib.import_module('services.research.g5_preparation')
    return module._load_inputs(path)


def _replace_value(value, old, new):
    if isinstance(value, dict):
        return {key: _replace_value(item, old, new) for key, item in value.items()}
    if isinstance(value, list):
        return [_replace_value(item, old, new) for item in value]
    return new if value == old else value


def test_g5_wrapper_reuses_strict_acquisition_validation(tmp_path):
    wrapper_path, acquire_path, wrapper = _valid_config_files(tmp_path)

    inputs = _load_inputs(wrapper_path)

    assert inputs.wrapper == wrapper
    assert inputs.acquire_path == acquire_path.absolute()
    assert len(inputs.acquire_data['spec'].series) == 1


def test_g5_preparation_inputs_are_deeply_immutable(tmp_path):
    wrapper_path, _, _ = _valid_config_files(tmp_path)

    inputs = _load_inputs(wrapper_path)

    with pytest.raises(TypeError):
        inputs.wrapper['workers'] = 2
    with pytest.raises(TypeError):
        inputs.acquire_data['root'] = tmp_path/'changed'


@pytest.mark.parametrize('change', [
    {'unexpected': 'field'},
    {'schema_version': 2},
    {'clock_mode': 'local_time'},
    {'cost_mode': 'net_scenarios'},
    {'workers': True},
    {'memory_budget_mb': '512'},
    {'split_id': ''},
    {'g4_acceptance_reference': ''},
])
def test_g5_wrapper_rejects_unknown_fields_and_invalid_types_or_modes(tmp_path, change):
    wrapper, _, _ = _valid_config_files(tmp_path, **change)

    with pytest.raises(ResearchError):
        _load_inputs(wrapper)


def test_g5_wrapper_rejects_missing_fields_and_invalid_acquisition_contracts(tmp_path):
    missing, _, _ = _valid_config_files(tmp_path/'missing', omit_wrapper_fields=('baseline_id',))
    with pytest.raises(ResearchError):
        _load_inputs(missing)

    invalid_acquisitions = [
        {'spec': {'unexpected': 'field'}},
        {'spec': {'descriptors': []}},
        {'spec': {'requested': {'start': '2021-01-02T00:00:00Z', 'end': '2021-01-01T00:00:00Z'}}},
    ]
    for index, changes in enumerate(invalid_acquisitions):
        invalid, _, _ = _valid_config_files(
            tmp_path/f'invalid-acquisition-{index}', acquisition_spec_changes=changes
        )
        with pytest.raises(ResearchError):
            _load_inputs(invalid)


def test_g5_wrapper_requires_cost_profile_only_for_net_scenarios(tmp_path):
    gross, _, _ = _valid_config_files(tmp_path)
    assert _load_inputs(gross).wrapper['cost_mode'] == 'gross_only'

    net, _, _ = _valid_config_files(
        tmp_path/'net', cost_mode='net_scenarios', cost_profile_id='COST-PROFILE-2026'
    )
    assert _load_inputs(net).wrapper['cost_profile_id'] == 'COST-PROFILE-2026'

    missing, _, _ = _valid_config_files(tmp_path/'missing', cost_mode='net_scenarios')
    with pytest.raises(ResearchError):
        _load_inputs(missing)

    unexpected, _, _ = _valid_config_files(tmp_path/'unexpected', cost_profile_id='COST-PROFILE-2026')
    with pytest.raises(ResearchError):
        _load_inputs(unexpected)


@pytest.mark.parametrize('budget', [True, 0, -1, 'nan', 'inf', '-inf'])
def test_g5_wrapper_rejects_invalid_memory_budget_and_workers(tmp_path, budget):
    encoded_budget = 512 if budget in ('nan', 'inf', '-inf') else budget
    wrapper, _, _ = _valid_config_files(tmp_path, memory_budget_mb=encoded_budget)
    if isinstance(budget, str):
        text = wrapper.read_text(encoding='utf-8').replace(
            f'"memory_budget_mb" = {encoded_budget}', f'"memory_budget_mb" = {budget}'
        )
        wrapper.write_text(text, encoding='utf-8')

    with pytest.raises(ResearchError):
        _load_inputs(wrapper)

    valid, _, _ = _valid_config_files(tmp_path/'valid', memory_budget_mb=1000000, workers=2)
    assert _load_inputs(valid).wrapper['memory_budget_mb'] == 1000000

    large_finite, _, _ = _valid_config_files(tmp_path/'large-finite', memory_budget_mb=10**400)
    assert _load_inputs(large_finite).wrapper['memory_budget_mb'] == 10**400

    for workers in (0, 3, -1, True):
        invalid, _, _ = _valid_config_files(tmp_path/f'workers-{workers}', workers=workers)
        with pytest.raises(ResearchError):
            _load_inputs(invalid)


def test_g5_paths_are_lexical_and_reject_unsafe_or_overlapping_targets(tmp_path):
    safe, _, _ = _valid_config_files(tmp_path/'safe')
    inputs = _load_inputs(safe)
    assert not Path(inputs.acquire_data['spec'].terminal['executable']).exists()
    assert not Path(inputs.acquire_data['spec'].terminal['expected_data_directory']).exists()

    account_path, _, _ = _valid_config_files(
        tmp_path/'account-path',
        acquisition_changes={
            'expected_data_directory': str(tmp_path/'account-path'/'account-research-data'),
        },
    )
    assert _load_inputs(account_path).acquire_data['spec'].terminal[
        'expected_data_directory'
    ].endswith('account-research-data')

    unsafe_terminals = [
        {'executable': 'relative/terminal64.exe'},
        {'executable': 'C:/research/../operations/terminal64.exe'},
        {'executable': 'C:/research/terminal64.exe:alternate'},
        {'executable': 'C:/research/terminal64.exe.'},
        {'expected_data_directory': 'C:/research/data '},
        None,
        None,
        None,
    ]
    for index, invalid_terminal in enumerate(unsafe_terminals):
        case_dir = tmp_path/f'unsafe-{index}'
        if index == 5:
            invalid_terminal = {'expected_data_directory': str(case_dir/'missing-terminal')}
        elif index == 6:
            invalid_terminal = {'forbidden_executables': [str(case_dir/'missing-terminal'/'terminal64.exe')]}
        elif index == 7:
            invalid_terminal = {'forbidden_data_directories': [str(case_dir/'missing-research-data'/'child')]}
        invalid, _, _ = _valid_config_files(
            case_dir, acquisition_changes=invalid_terminal
        )
        with pytest.raises(ResearchError):
            _load_inputs(invalid)


def test_g5_wrapper_rejects_invalid_or_credential_shaped_references(tmp_path):
    bad_wrappers = [
        {'g4_acceptance_reference': 'EXAMPLE-ACCEPTANCE'},
        {'human_approval_reference': 'G5-TOKEN-DO-NOT-KEEP'},
        {'human_approval_reference': 'G4-ACCEPTANCE-2026'},
        {'human_approval_reference': 'sk-live-ABCDEFGHIJKLMNOPQRSTUVWX123456'},
        {'split_id': 'password-1234'},
        {'baseline_id': 'placeholder-baseline'},
        {'access_token': 'value-that-must-not-leak'},
    ]
    for index, changes in enumerate(bad_wrappers):
        wrapper, _, _ = _valid_config_files(tmp_path/f'bad-wrapper-{index}', **changes)
        with pytest.raises(ResearchError) as raised:
            _load_inputs(wrapper)
        assert 'DO-NOT-KEEP' not in str(raised.value)
        assert 'value-that-must-not-leak' not in str(raised.value)

    bad_acquisition = [
        {'policy_exception_reference': 'G4-ACCEPTANCE-2026'},
        {'provisioning_approval_reference': 'not-approved'},
        {'policy_exception_reference': 'API-TOKEN-DO-NOT-KEEP'},
        {'credential': 'SECRET-VALUE-DO-NOT-KEEP'},
    ]
    for index, changes in enumerate(bad_acquisition):
        wrapper, _, _ = _valid_config_files(
            tmp_path/f'bad-acquire-{index}', acquisition_changes=changes
        )
        with pytest.raises(ResearchError) as raised:
            _load_inputs(wrapper)
        assert 'DO-NOT-KEEP' not in str(raised.value)
        assert 'SECRET-VALUE-DO-NOT-KEEP' not in str(raised.value)


@pytest.mark.parametrize('field,value', [
    ('source.broker_server', 'sk-live-ABCDEFGHIJKLMNOPQRSTUVWX123456'),
    ('source.source_uid', '123456789'),
])
def test_g5_rejects_sensitive_values_that_would_be_emitted_in_scope(tmp_path, field, value):
    configuration = importlib.import_module('services.research.configuration')
    example = configuration.load_config(ROOT/'docs/research/examples/acquire.toml', kind='acquire')
    spec = to_jsonable(example['spec'])
    old_value = (
        spec['source']['source_uid'] if field == 'source.source_uid'
        else spec['source']['broker_server']
    )
    spec = _replace_value(spec, old_value, value)
    wrapper_path, _, _ = _valid_config_files(
        tmp_path,
        acquisition_spec_changes={key: item for key, item in spec.items() if key != 'terminal'},
    )

    with pytest.raises(ResearchError) as raised:
        _load_inputs(wrapper_path)

    assert raised.value.code == 'invalid_preparation_config'
    assert value not in str(raised.value)


@pytest.mark.parametrize('field', ['source_uid', 'broker_server', 'feed_label', 'broker_symbol'])
@pytest.mark.parametrize('value', ['1234567', 'ID1234567', 'AIza'+'A'*35])
def test_g5_receipt_rejects_sensitive_public_identity(tmp_path, capsys, field, value):
    configuration = importlib.import_module('services.research.configuration')
    example = configuration.load_config(ROOT/'docs/research/examples/acquire.toml', kind='acquire')
    spec = to_jsonable(example['spec'])
    old_value = (
        spec['series'][0]['broker_symbol'] if field == 'broker_symbol'
        else spec['source'][field]
    )
    spec = _replace_value(spec, old_value, value)
    if field == 'broker_symbol':
        for descriptor in spec['descriptors']:
            descriptor['aliases'][value] = descriptor['aliases'].pop(old_value)
    wrapper_path, acquire_path, _ = _valid_config_files(
        tmp_path, acquisition_spec_changes={key: item for key, item in spec.items() if key != 'terminal'},
    )
    # These are valid acquisition identities, so only G5's publication boundary
    # can prevent them appearing in a successful receipt.
    configuration.load_config(acquire_path, kind='acquire')
    module = importlib.import_module('services.research.g5_preparation')

    with pytest.raises(ResearchError) as raised:
        module.prepare(wrapper_path)

    assert raised.value.code == 'invalid_preparation_config'
    assert value not in str(raised.value)
    captured = capsys.readouterr()
    assert captured.out == captured.err == ''


def test_g5_rejects_credential_shaped_keys_in_acquisition_metadata(tmp_path):
    tmp_path = tmp_path.parent/'neutral-fixture'
    configuration = importlib.import_module('services.research.configuration')
    example = configuration.load_config(ROOT/'docs/research/examples/acquire.toml', kind='acquire')
    spec = to_jsonable(example['spec'])
    spec['descriptors'][0]['aliases']['api_key'] = 'fixture-only-value'
    wrapper_path, _, _ = _valid_config_files(
        tmp_path, acquisition_spec_changes={'descriptors': spec['descriptors']}
    )

    with pytest.raises(ResearchError) as raised:
        _load_inputs(wrapper_path)

    assert raised.value.code == 'invalid_preparation_config'
    assert 'fixture-only-value' not in str(raised.value)


def test_g5_acquisition_hash_and_validation_use_one_byte_snapshot(tmp_path, monkeypatch):
    wrapper_path, acquire_path, _ = _valid_config_files(tmp_path)
    original_bytes = acquire_path.read_bytes()
    changed_bytes = original_bytes.replace(b'EXAMPLE-NOT-APPROVED', b'BROKER-CHANGED-2026')
    assert changed_bytes != original_bytes
    module = importlib.import_module('services.research.g5_preparation')
    original_loader = module.load_config

    def change_file_before_validation(path, *, kind, contents=None):
        path.write_bytes(changed_bytes)
        if contents is None:
            return original_loader(path, kind=kind)
        return original_loader(path, kind=kind, contents=contents)

    monkeypatch.setattr(module, 'load_config', change_file_before_validation)

    inputs = _load_inputs(wrapper_path)

    assert inputs.acquire_config_sha256 == hashlib.sha256(original_bytes).hexdigest()
    assert inputs.acquire_data['spec'].source.broker_server == 'EXAMPLE-NOT-APPROVED'
    assert acquire_path.read_bytes() == changed_bytes


def test_g5_receipt_is_deterministic_redacted_and_bound_to_inputs(tmp_path):
    wrapper_path, acquire_path, wrapper = _valid_config_files(tmp_path)
    module = importlib.import_module('services.research.g5_preparation')

    receipt = module.prepare(wrapper_path)
    reordered_path = config(tmp_path/'g5-reordered.toml', **dict(reversed(tuple(wrapper.items()))))
    reordered = module.prepare(reordered_path)

    assert canonical_json(receipt) == canonical_json(reordered)
    assert receipt == {
        'status': 'prepared',
        'authorization': 'not_granted',
        'preparation_fingerprint': receipt['preparation_fingerprint'],
        'acquire_config': {
            'path_sha256': receipt['acquire_config']['path_sha256'],
            'config_sha256': receipt['acquire_config']['config_sha256'],
        },
        'scope': {
            'source': {
                'source_uid': 'fixture-example',
                'broker_server': 'EXAMPLE-NOT-APPROVED',
                'feed_label': 'fixture',
            },
            'series': [{
                'source_uid': 'fixture-example',
                'broker_symbol': 'GOLD',
                'timeframe': 'M15',
            }],
            'requested_range': {'start': 1577836800, 'end': 1578009600},
            'clock_mode': 'native_input_parity',
            'cost_mode': 'gross_only',
        },
        'approvals': {
            'g4_acceptance_present': True,
            'policy_exception_present': True,
            'provisioning_present': True,
            'human_approval_present': True,
        },
        'checks': {
            'paths_structurally_safe': True,
            'approval_references_structurally_valid': True,
            'credentials_absent': True,
        },
        'pending_checks': [
            'filesystem_existence_and_identity',
            'runtime_terminal_and_data_directory_identity_after_initialize',
            'external_approval_authenticity',
        ],
    }
    for digest in (
        receipt['preparation_fingerprint'], receipt['acquire_config']['path_sha256'],
        receipt['acquire_config']['config_sha256'],
    ):
        assert len(digest) == 64
        assert all(character in '0123456789abcdef' for character in digest)

    terminal = module._load_inputs(wrapper_path).acquire_data['spec'].terminal
    hidden_values = (
        wrapper['g4_acceptance_reference'], wrapper['human_approval_reference'],
        terminal['policy_exception_reference'], terminal['provisioning_approval_reference'],
        terminal['executable'], terminal['expected_data_directory'],
        *terminal['forbidden_executables'], *terminal['forbidden_data_directories'],
    )
    serialized = canonical_json(receipt)
    assert all(value not in serialized for value in hidden_values)

    different_reference_path = config(
        tmp_path/'g5-different-reference.toml',
        **{**wrapper, 'human_approval_reference': 'G5-REVIEW-NEW-2026'},
    )
    assert module.prepare(different_reference_path)['preparation_fingerprint'] == receipt['preparation_fingerprint']

    different_metadata_path = config(
        tmp_path/'g5-different-metadata.toml', **{**wrapper, 'split_id': 'SPLIT-OTHER-2026'},
    )
    assert module.prepare(different_metadata_path)['preparation_fingerprint'] != receipt['preparation_fingerprint']

    alternate_directory = tmp_path/'alternate'
    alternate_directory.mkdir()
    alternate_acquire = alternate_directory/'acquire.toml'
    alternate_acquire.write_bytes(acquire_path.read_bytes())
    different_path_wrapper = config(
        tmp_path/'g5-different-path.toml',
        **{**wrapper, 'acquire_config': 'alternate/acquire.toml'},
    )
    assert module.prepare(different_path_wrapper)['preparation_fingerprint'] != receipt['preparation_fingerprint']

    acquire_path.write_bytes(acquire_path.read_bytes() + b'\n# content fingerprint change\n')
    different_content = module.prepare(wrapper_path)
    assert different_content['acquire_config']['config_sha256'] != receipt['acquire_config']['config_sha256']
    assert different_content['preparation_fingerprint'] != receipt['preparation_fingerprint']
