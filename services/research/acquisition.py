"""Bounded, resumable range acquisition; this module never connects a provider."""
from dataclasses import replace

from .contracts import (
    AcquisitionResult, AttemptRecord, ChunkRequest, ResearchError, TIMEFRAME_SECONDS,
    TimeRange, fingerprint,
)
from .validation import audit_coverage, validate_bar


def _descriptors(spec):
    physical = {(key.source_uid, key.broker_symbol) for key in spec.series}
    resolved = {}
    for desc in spec.descriptors:
        if desc.source != spec.source:
            raise ResearchError('source_identity_mismatch')
        if desc.instrument_key is not None:
            identity = (desc.instrument_key.source_uid, desc.instrument_key.broker_symbol)
        elif len(physical) == 1:
            identity = next(iter(physical))
        else:
            raise ResearchError('ambiguous_descriptor', 'multiple instruments need explicit descriptor instrument_key')
        if identity not in physical or identity in resolved:
            raise ResearchError('ambiguous_descriptor')
        resolved[identity] = desc
    if set(resolved) != physical:
        raise ResearchError('missing_descriptor')
    return resolved


def plan_chunks(spec):
    if (any(type(v) is not int or v < 1 for v in (spec.m5_chunk_days, spec.other_chunk_days, spec.max_attempts))
            or spec.max_attempts > 3 or not spec.series or len(set(spec.series)) != len(spec.series)
            or type(spec.closed_at_utc) is not int):
        raise ResearchError('invalid_acquisition_policy')
    descriptors = _descriptors(spec)
    if any(key.source_uid != spec.source.source_uid for key in spec.series):
        raise ResearchError('source_identity_mismatch')
    chunks = []
    for key in spec.series:
        desc = descriptors[key.source_uid, key.broker_symbol]
        policy = fingerprint({'acquisition_schema': 1, 'coverage_schema': 1, 'grid': 'UTC-fixed-v1',
                              'descriptor': desc.descriptor_hash, 'max_attempts': spec.max_attempts,
                              'm5_chunk_days': spec.m5_chunk_days, 'other_chunk_days': spec.other_chunk_days})
        size = (spec.m5_chunk_days if key.timeframe == 'M5' else spec.other_chunk_days) * 86400
        for start in range(spec.requested.start, spec.requested.end, size):
            interval = TimeRange(start, min(start + size, spec.requested.end))
            chunk_id = fingerprint(['chunk-v1', key, interval, spec.closed_at_utc, policy])
            chunks.append(ChunkRequest(chunk_id, key, interval, spec.closed_at_utc, policy))
    return tuple(chunks)


def acquire(spec, provider, archive, *, sleep, dry_run=False):
    planned = plan_chunks(spec)
    if dry_run:
        return AcquisitionResult('dry_run', (), (), (), planned)
    descriptors = _descriptors(spec)
    reports, ids = [], []
    for request in planned:
        old = archive.checkpoint(request.chunk_id)
        if old is not None and not spec.refresh:
            if (old.key, old.requested, old.closed_at_utc) != (request.series, request.requested, request.closed_at_utc):
                raise ResearchError('checkpoint_identity_mismatch')
            reports.append(old)
            ids.append(request.chunk_id)
            continue
        desc = descriptors[request.series.source_uid, request.series.broker_symbol]
        accepted, quarantine, attempts = {}, {}, []
        stagnant = 0
        total_duplicates, total_revisions = 0, 0
        report = None
        for ordinal in range(1, spec.max_attempts + 1):
            before = dict(accepted)
            error_code, error_message, rows = None, None, ()
            try:
                fetched = provider.fetch(request)
                rows, error_code, error_message = fetched.bars, fetched.error_code, fetched.error_message
            except Exception as exc:
                # An unexpected provider exception does not expose its arguments
                # (which might contain credentials) in portable audit records.
                error_code = exc.code if isinstance(exc, ResearchError) else f'provider_exception:{type(exc).__name__}'
            invalid, outside, unclosed = [], 0, 0
            duplicates, revisions = 0, 0
            for bar in rows:
                try:
                    validate_bar(bar)
                    if bar.open_time_utc % TIMEFRAME_SECONDS[request.series.timeframe]:
                        raise ResearchError('unaligned_timestamp')
                except ResearchError as exc:
                    diagnostic = {'time': bar.open_time_utc, 'code': exc.code, 'payload_repr': repr(bar)}
                    quarantine[bar.open_time_utc] = diagnostic
                    invalid.append(diagnostic)
                    continue
                t = bar.open_time_utc
                if not request.requested.start <= t < request.requested.end:
                    outside += 1
                    continue
                if t + TIMEFRAME_SECONDS[request.series.timeframe] > request.closed_at_utc:
                    unclosed += 1
                    continue
                if t in accepted:
                    duplicates += 1
                    revisions += accepted[t] != bar
                accepted[t] = bar
                quarantine.pop(t, None)
            total_duplicates += duplicates
            total_revisions += revisions
            report = audit_coverage(request.series, tuple(accepted.values()), request.requested,
                                    calendar=desc.calendar, closed_at_utc=request.closed_at_utc)
            errors = tuple(sorted({f'invalid_bar:{q["code"]}:{t}' for t, q in quarantine.items()} |
                                  ({error_code} if error_code else set())))
            if errors:
                report = replace(report, status='error' if quarantine or not accepted else 'partial', errors=errors)
            report = replace(report, duplicates=total_duplicates, revisions=total_revisions)
            progress = accepted != before
            stagnant = 0 if progress else stagnant + 1
            attempts.append(AttemptRecord(request.chunk_id, ordinal,
                'error' if error_code else 'partial' if report.status != 'complete' else 'complete',
                error_code, error_message, len(rows), len(accepted),
                {'quarantine': invalid, 'filtered_outside': outside, 'filtered_not_closed': unclosed,
                 'progress': progress, 'duplicates': duplicates, 'revisions': revisions}))
            if report.status == 'complete' or stagnant >= 2 or ordinal == spec.max_attempts:
                break
            sleep(float(ordinal))
        archive.commit_chunk(request, tuple(accepted[t] for t in sorted(accepted)), report,
                             descriptor=desc, attempts=tuple(attempts))
        reports.append(report)
        ids.append(request.chunk_id)
    # Return a report per requested series, not a misleading list of chunk
    # successes. Read from the archive snapshot, including skipped checkpoints.
    aggregated = []
    with archive.snapshot() as snap:
        for key in spec.series:
            desc = descriptors[key.source_uid, key.broker_symbol]
            bars = tuple(snap.read_series(key, spec.requested))
            effective = snap.series_audit(key, spec.requested)
            report = audit_coverage(key, bars, spec.requested, calendar=desc.calendar, closed_at_utc=spec.closed_at_utc)
            errors = tuple(sorted(set(report.errors) | set(effective.unresolved_errors)))
            statuses = {seg.status for seg in effective.effective_segments}
            status = report.status
            if errors:
                status = 'error' if status == 'error' or not bars else 'partial'
                if any(error.startswith('invalid_bar:') for error in errors):
                    status = 'error'
            elif statuses - {'complete'} and status == 'complete':
                status = 'unknown' if 'unknown' in statuses else 'partial'
            selected = [chunk for chunk in reports if chunk.key == key]
            aggregated.append(replace(report, status=status, errors=errors,
                duplicates=sum(chunk.duplicates for chunk in selected),
                revisions=sum(chunk.revisions for chunk in selected)))
    errors = tuple(sorted({error for report in aggregated for error in report.errors}))
    return AcquisitionResult('complete' if all(r.status == 'complete' for r in aggregated) else 'partial',
                             tuple(ids), tuple(aggregated), errors, planned)
