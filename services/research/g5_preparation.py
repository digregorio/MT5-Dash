"""Offline-only validation for preparing a redacted G5 review receipt."""
from dataclasses import dataclass
import hashlib
import math
import ntpath
from pathlib import Path
import re
import tomllib

from .acquisition import plan_chunks
from .configuration import load_config
from .contracts import ResearchError, fingerprint, immutable, to_jsonable

_REQUIRED_FIELDS = frozenset({
    'schema_version', 'acquire_config', 'g4_acceptance_reference',
    'human_approval_reference', 'clock_mode', 'cost_mode', 'split_id',
    'baseline_id', 'memory_budget_mb', 'workers',
})
_OPTIONAL_FIELDS = frozenset({'cost_profile_id'})
_REFERENCE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{2,127}\Z')
_IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{2,127}\Z')
_PLACEHOLDERS = ('placeholder', 'example', 'tbd', 'change-me', 'not-approved')
_CREDENTIAL_WORD = re.compile(r'password|passwd|secret|token|credential|account|login', re.I)
_CREDENTIAL_KEY = re.compile(
    r'password|passwd|secret|token|credential|account|login|'
    r'api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|'
    r'auth(?:entication)?[_-]?token',
    re.I,
)
_NON_PUBLIC_PATH_FIELDS = frozenset({
    'acquire_config', 'root', 'archive', 'destination', 'executable',
    'expected_data_directory', 'forbidden_executables', 'forbidden_data_directories',
})
_CREDENTIAL_VALUE = re.compile(
    r'\b(?:sk|pk|rk|api|access|secret|token)[_-](?:live|test|prod|production)[_-][A-Za-z0-9_-]{12,}\b'
    r'|\bAKIA[0-9A-Z]{16}\b'
    r'|\bgh[pousr]_[A-Za-z0-9]{20,}\b'
    r'|\bxox[baprs]-[A-Za-z0-9-]{20,}\b'
    r'|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b'
    r'|\bAIza[0-9A-Za-z_-]{35}\b'
    r'|(?<!\d)\d{6,}(?!\d)',
    re.I,
)


def _sensitive_string(value):
    return bool(_CREDENTIAL_WORD.search(value) or _CREDENTIAL_VALUE.search(value))


@dataclass(frozen=True)
class PreparationInputs:
    wrapper: dict[str, object]
    acquire_path: Path
    acquire_path_sha256: str
    acquire_config_sha256: str
    acquire_data: dict[str, object]


def _reference(value):
    if (type(value) is not str or not _REFERENCE.fullmatch(value)
            or any(marker in value.casefold() for marker in _PLACEHOLDERS)
            or _sensitive_string(value)):
        raise ResearchError('invalid_preparation_config')
    return value


def _identifier(value):
    if (type(value) is not str or not _IDENTIFIER.fullmatch(value)
            or any(marker in value.casefold() for marker in _PLACEHOLDERS)
            or _sensitive_string(value)):
        raise ResearchError('invalid_preparation_config')
    return value


def _scan_credentials(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if _CREDENTIAL_KEY.search(key):
                raise ResearchError('invalid_preparation_config')
            if key in _NON_PUBLIC_PATH_FIELDS:
                continue
            _scan_credentials(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _scan_credentials(item)
    elif isinstance(value, str) and _sensitive_string(value):
        raise ResearchError('invalid_preparation_config')


def _lexical_path(value):
    if type(value) is not str or not value.strip() or '\x00' in value:
        raise ResearchError('invalid_preparation_config')
    normalized_separators = value.replace('/', '\\')
    if normalized_separators.startswith(('\\\\?\\', '\\\\.\\')):
        raise ResearchError('invalid_preparation_config')
    if not ntpath.isabs(normalized_separators):
        raise ResearchError('invalid_preparation_config')
    drive, tail = ntpath.splitdrive(normalized_separators)
    if ':' in tail or (':' in drive and not re.fullmatch(r'[A-Za-z]:', drive)):
        raise ResearchError('invalid_preparation_config')
    components = normalized_separators.split('\\')
    if re.fullmatch(r'[A-Za-z]:', components[0]):
        components = components[1:]
    for part in components:
        if part == '..' or part.endswith(('.', ' ')) or ':' in part:
            raise ResearchError('invalid_preparation_config')
    result = ntpath.normcase(ntpath.normpath(normalized_separators))
    return result.casefold()


def _paths_overlap(path, other):
    try:
        return ntpath.commonpath((path, other)).casefold() in (path, other)
    except ValueError:
        return False


def _validate_terminal_paths(terminal):
    executable = _lexical_path(terminal['executable'])
    data_directory = _lexical_path(terminal['expected_data_directory'])
    forbidden = tuple(
        _lexical_path(path)
        for path in (*terminal['forbidden_executables'], *terminal['forbidden_data_directories'])
    )
    if _paths_overlap(executable, data_directory):
        raise ResearchError('invalid_preparation_config')
    for target in (executable, data_directory):
        if any(_paths_overlap(target, excluded) for excluded in forbidden):
            raise ResearchError('invalid_preparation_config')


def _load_inputs(config_path: Path) -> PreparationInputs:
    """Validate wrapper and acquisition files without inspecting target paths."""
    wrapper_path = Path(config_path).absolute()
    try:
        with wrapper_path.open('rb') as stream:
            wrapper = tomllib.load(stream)
    except (OSError, ValueError):
        raise ResearchError('invalid_preparation_config') from None

    if not isinstance(wrapper, dict) or not _REQUIRED_FIELDS <= wrapper.keys():
        raise ResearchError('invalid_preparation_config')
    if wrapper.keys() - (_REQUIRED_FIELDS | _OPTIONAL_FIELDS):
        raise ResearchError('invalid_preparation_config')
    if type(wrapper['schema_version']) is not int or wrapper['schema_version'] != 1:
        raise ResearchError('invalid_preparation_config')
    if wrapper['clock_mode'] not in ('native_input_parity', 'historical_verified'):
        raise ResearchError('invalid_preparation_config')
    if wrapper['cost_mode'] not in ('net_scenarios', 'gross_only'):
        raise ResearchError('invalid_preparation_config')
    if (type(wrapper['memory_budget_mb']) not in (int, float)
            or (type(wrapper['memory_budget_mb']) is float
                and not math.isfinite(wrapper['memory_budget_mb']))
            or wrapper['memory_budget_mb'] <= 0):
        raise ResearchError('invalid_preparation_config')
    if type(wrapper['workers']) is not int or wrapper['workers'] not in (1, 2):
        raise ResearchError('invalid_preparation_config')
    if wrapper['cost_mode'] == 'net_scenarios':
        if 'cost_profile_id' not in wrapper:
            raise ResearchError('invalid_preparation_config')
        _identifier(wrapper['cost_profile_id'])
    elif 'cost_profile_id' in wrapper:
        raise ResearchError('invalid_preparation_config')

    _reference(wrapper['g4_acceptance_reference'])
    _reference(wrapper['human_approval_reference'])
    _identifier(wrapper['split_id'])
    _identifier(wrapper['baseline_id'])
    _scan_credentials(wrapper)
    if not isinstance(wrapper['acquire_config'], str) or not wrapper['acquire_config'].strip():
        raise ResearchError('invalid_preparation_config')

    acquire_path = (wrapper_path.parent / wrapper['acquire_config']).absolute()
    try:
        acquire_bytes = acquire_path.read_bytes()
        acquire_path_sha256 = hashlib.sha256(
            str(acquire_path).replace('\\', '/').casefold().encode('utf-8')
        ).hexdigest()
        acquire_config_sha256 = hashlib.sha256(acquire_bytes).hexdigest()
        acquire_data = load_config(acquire_path, kind='acquire', contents=acquire_bytes)
        plan_chunks(acquire_data['spec'])
    except ResearchError as exc:
        raise ResearchError(exc.code) from None
    except OSError:
        raise ResearchError('invalid_preparation_config') from None

    terminal = acquire_data['spec'].terminal
    _reference(terminal['policy_exception_reference'])
    _reference(terminal['provisioning_approval_reference'])
    _validate_terminal_paths(terminal)
    _scan_credentials(to_jsonable(acquire_data))
    references = (
        wrapper['g4_acceptance_reference'], wrapper['human_approval_reference'],
        terminal['policy_exception_reference'], terminal['provisioning_approval_reference'],
    )
    if len({value.casefold() for value in references}) != len(references):
        raise ResearchError('invalid_preparation_config')

    return PreparationInputs(
        wrapper=immutable(wrapper), acquire_path=acquire_path,
        acquire_path_sha256=acquire_path_sha256,
        acquire_config_sha256=acquire_config_sha256,
        acquire_data=immutable(acquire_data),
    )


def prepare(config_path: Path) -> dict[str, object]:
    """Return the deterministic, redacted structural-preparation receipt."""
    inputs = _load_inputs(config_path)
    wrapper = inputs.wrapper
    spec = inputs.acquire_data['spec']
    terminal = spec.terminal

    sanitized_wrapper = {
        key: value for key, value in wrapper.items()
        if key not in {
            'acquire_config', 'g4_acceptance_reference', 'human_approval_reference',
        }
    }
    sanitized_wrapper.update({
        'acquire_config': {
            'path_sha256': inputs.acquire_path_sha256,
            'config_sha256': inputs.acquire_config_sha256,
        },
        'g4_acceptance_reference': {'present': True, 'valid': True},
        'human_approval_reference': {'present': True, 'valid': True},
        'policy_exception_reference': {'present': True, 'valid': True},
        'provisioning_approval_reference': {'present': True, 'valid': True},
    })
    preparation_fingerprint = fingerprint({
        'schema': 'g5-preparation-v1',
        'wrapper': sanitized_wrapper,
        'acquire_config': {
            'path_sha256': inputs.acquire_path_sha256,
            'config_sha256': inputs.acquire_config_sha256,
        },
    })

    return {
        'status': 'prepared',
        'authorization': 'not_granted',
        'preparation_fingerprint': preparation_fingerprint,
        'acquire_config': {
            'path_sha256': inputs.acquire_path_sha256,
            'config_sha256': inputs.acquire_config_sha256,
        },
        'scope': {
            'source': {
                'source_uid': spec.source.source_uid,
                'broker_server': spec.source.broker_server,
                'feed_label': spec.source.feed_label,
            },
            'series': [{
                'source_uid': item.source_uid,
                'broker_symbol': item.broker_symbol,
                'timeframe': item.timeframe,
            } for item in spec.series],
            'requested_range': {
                'start': spec.requested.start,
                'end': spec.requested.end,
            },
            'clock_mode': wrapper['clock_mode'],
            'cost_mode': wrapper['cost_mode'],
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
