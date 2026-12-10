"""Deterministic, evidence-first reports. Regeneration never opens a dataset."""
import hashlib
import json

from .contracts import ResearchError, to_jsonable


def _block(value):
    return '```json\n'+json.dumps(to_jsonable(value),ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n```\n'


def render_report(run,metrics,evaluation,*,job_diagnostics=None)->str:
    publication = run.diagnostics.get('publication',{})
    spec = publication.get('spec',{})
    partial = run.status != 'complete'
    if job_diagnostics is None:
        job_diagnostics = {j.fingerprint:{'status':j.status,'diagnostics':j.diagnostics} for j in run.jobs}
    sections = [f'# Offline research — {"PARTIAL — not a complete result" if partial else "complete technical execution"}\n',
        f'Run: `{run.fingerprint}`. Statistical conclusions are separate from technical completion.\n',
        '## Conclusion and all declared cohorts\n',_block(evaluation),
        'Partial runs are diagnostic only; no complete trade/metric artifact is published.\n' if partial else
        'Every declared variant/scenario is retained; no best-only selection. Zero signals do not prove absence of edge.\n',
        '## Quality inventory — including failed and empty jobs\n',_block(run.quality),
        '## Protocol, variants, costs, sources and attempts\n',_block(spec),
        _block(publication.get('campaign',{})),
        'Campaign snapshot is taken at attempt start, before replay; final attempt status is in the campaign registry. '
        'Prior-period references are disclosures, not a technical prevention of unregistered human selection.\n',
        '## Dataset coverage, context, warmup and tail; aggregate audit\n',_block(publication.get('dataset',{})),
        '## ICT claims — never interchangeable\n',
        'native_parity: see individual clock_assessment (or not_tested). operational_parity: not_claimed. '
        'historical_fidelity: see clock_assessment; native_input_parity is diagnostic/unverified. '
        'historical_verified requires evidenced UTC epochs/calendar and zero broker offset over context/evaluation/tail.\n',
        '## Job diagnostics and execution observations\n',
        _block({'status':run.status,'diagnostics':{k:v for k,v in run.diagnostics.items() if k!='publication'},
                'jobs':{key:{'status':value['status'],'diagnostics':value['diagnostics']}
                        for key,value in job_diagnostics.items()}}),
        '## Descriptive results — gross and net R, states and periods\n',
        'Suppressed for a PARTIAL run.\n' if partial else _block(metrics),
        '## Reproducibility — transitive source_manifest and runtime/resources\n',_block(publication.get('code',{})),
        '## Limitations\n',
        'R drawdown is a normalized trade curve, NOT a funded portfolio or monetary equity. '
        'Paths/feeds/scenarios are alternatives, not extra independent trades. '
        'Costs use entry_locked; net_scenarios requires explicit baseline/stress, gross_only cannot support a historical classification. '
        'Weekly resampling uses entry_utc, not exit week; common weeks do not remove all dependence. '
        'Native fills are not bid/ask trigger, slippage, gap or intrabar-order validation. '
        'Coverage, warmup, tail/censoring, calendar/clock, sample size, survival/listing and human-selection biases remain. '
        'Fixture evidence does not validate a real feed. No live, MT5 acquisition or G5 authorization follows.\n']
    return '\n'.join(sections)


def regenerate_report(run_directory):
    from .artifacts import _atomic, _lock, read_bundle, research_path
    directory = research_path(run_directory)
    # Lock outside the strict bundle so no new member can escape verification.
    with _lock(directory.parent/f'.{directory.name}.report.lock'):
        bundle = read_bundle(directory,missing_report=True)
        text = render_report(bundle['run'],bundle['metrics'],bundle['evaluation'],
                             job_diagnostics=bundle['job_diagnostics'])
        if hashlib.sha256(text.encode('utf-8')).hexdigest() != bundle['manifest']['files']['report.md']:
            raise ResearchError('artifact_hash_mismatch')
        _atomic(directory/'report.md',text.encode('utf-8'))
    return directory/'report.md'
