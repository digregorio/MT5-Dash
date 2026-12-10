"""Explicit, offline-first command boundary; no eager provider/engine imports."""
import argparse
from dataclasses import replace
from pathlib import Path
import sys

from .configuration import load_config
from .contracts import ResearchError, canonical_json


def _parser():
    parser = argparse.ArgumentParser(description='Offline historical research; real acquisition requires separate G5 approvals.')
    sub = parser.add_subparsers(dest='command',required=True)
    acquire = sub.add_parser('acquire',help='plan history or explicitly approved read-only acquisition')
    acquire.add_argument('--config',type=Path,required=True)
    acquire.add_argument('--allow-mt5',action='store_true')
    acquire.add_argument('--dry-run',action='store_true')
    acquire.add_argument('--refresh',action='store_true')
    for name in ('audit','freeze'):
        child = sub.add_parser(name,help='audit archive coverage' if name=='audit' else 'freeze an immutable dataset')
        child.add_argument('--archive',type=Path,required=True)
        child.add_argument('--config',type=Path,required=True)
        if name=='freeze': child.add_argument('--allow-partial',action='store_true')
    run = sub.add_parser('run',help='run adapters against an offline frozen dataset')
    run.add_argument('--dataset',type=Path,required=True)
    run.add_argument('--config',type=Path,required=True)
    report = sub.add_parser('report',help='regenerate a verified report without replay or dataset')
    report.add_argument('--run',type=Path,required=True)
    prepare = sub.add_parser('g5-prepare',help='validate inputs offline for later G5 review')
    prepare.add_argument('--config',type=Path,required=True)
    return parser


def _emit(value):
    print(canonical_json(value))


def _dispatch(args):
    if args.command=='g5-prepare':
        from .g5_preparation import prepare
        _emit(prepare(args.config))
        return 0
    from .artifacts import research_path
    if args.command=='report':
        from .reporting import regenerate_report
        path = regenerate_report(research_path(args.run))
        _emit({'path':str(path)})
        return 0
    kind = 'dataset' if args.command in ('audit','freeze') else args.command
    data = load_config(args.config,kind=kind)
    spec, root = data['spec'],data['root']
    if args.command=='acquire':
        from .acquisition import acquire, plan_chunks
        spec = replace(spec,refresh=args.refresh or spec.refresh)
        pending = [k for k in ('exclusive_research_ack','policy_exception_reference','provisioning_approval_reference') if not spec.terminal[k]]
        if args.dry_run:
            _emit({'status':'dry_run','planned':plan_chunks(spec),'archive':str(data['archive']),
                   'root':str(root),'pending_approvals':pending,'refresh':spec.refresh,
                   'allow_mt5':args.allow_mt5,'authorization':'not_granted_by_dry_run'})
            return 0
        if not args.allow_mt5: raise ResearchError('mt5_not_allowed')
        if pending: raise ResearchError('approvals_required')
        # No provider module, SDK, archive or runtime directory before the
        # explicit branch and approvals. Provider independently checks paths
        # before importing its SDK and checks runtime identity afterwards.
        from .providers.mt5 import MT5HistoricalProvider
        from .archive import HistoryArchive
        import time
        provider = MT5HistoricalProvider(spec.terminal,spec.source)
        try:
            provider.connect(allow_mt5=True)
            with _archive(data['archive'],root,create=True) as archive:
                result = acquire(spec,provider,archive,sleep=time.sleep)
        finally:
            provider.close()
        _emit(result)
        return 0 if result.status=='complete' else 3
    if args.command in ('audit','freeze'):
        path = research_path(args.archive)
        if not path.is_relative_to(root): raise ResearchError('unsafe_path')
        from .datasets import _effective_coverage, _resolve_descriptors, _validate_rows, freeze_dataset
        with _archive(path,root) as archive:
            if args.command=='audit':
                reports = []
                with archive.snapshot() as snapshot:
                    for key in spec.series:
                        bars = tuple(snapshot.read_series(key,spec.interval))
                        _validate_rows(key,bars,spec)
                        audit = snapshot.series_audit(key,spec.interval)
                        descriptors,ranges,outside = _resolve_descriptors(audit,spec.interval)
                        reports.append(_effective_coverage(key,bars,spec,audit,descriptors,ranges,outside))
                _emit({'reports':reports})
                return 0 if all(r.status=='complete' for r in reports) else 2
            dataset = freeze_dataset(archive,spec,data['destination'],allow_partial=args.allow_partial)
        _emit({'path':str(dataset.path),'dataset_id':dataset.manifest.dataset_id})
        return 0 if all(s['coverage']['status']=='complete' for s in dataset.manifest.semantic['series']) else 3
    from .artifacts import execute_run, read_bundle
    from .datasets import open_dataset
    from .registry import default_registry
    dataset_path = research_path(args.dataset)
    if not dataset_path.is_dir(): raise ResearchError('dataset_not_found')
    dataset = open_dataset(dataset_path)
    paths = execute_run(spec,dataset,default_registry(),root)
    run = read_bundle(paths.root)['run']
    _emit({'path':str(paths.root),'run_id':run.fingerprint,'status':run.status})
    if run.status!='complete': return 3
    return 2 if any(i.severity=='blocking' for i in run.quality.issues) else 0


def _archive(path,root,*,create=False):
    from contextlib import contextmanager
    from .archive import HistoryArchive
    @contextmanager
    def opened():
        if not create and not path.is_file(): raise ResearchError('archive_not_found')
        archive = HistoryArchive(path,root=root,forbidden=(root/'ops.sqlite',))
        try: yield archive
        finally: archive.close()
    return opened()


def main(argv=None)->int:
    try:
        args = _parser().parse_args(argv)
        return _dispatch(args)
    except ResearchError as exc:
        print(f'research: {exc.code}',file=sys.stderr)
        return 2
    except Exception as exc:
        # Never leak terminal/credential-bearing exception arguments.
        print(f'research: unexpected_error ({type(exc).__name__})',file=sys.stderr)
        return 4
