"""CLI unica do laboratorio ORB-fade (plano G1-G3, Task 10; dono unico).

Subcomandos: ``audit-csv``, ``replay-e0``, ``run-g1``, ``run-g2``,
``calibrate``, ``run-g3``. Exit codes: ``0`` ok, ``2`` gate/manifesto
bloqueado (``run-g2`` recusa antes de qualquer trade), ``3``
integridade/``oracle_unreconciled``, ``4`` config/uso.

A CLI nunca commita: ``run-g1`` escreve candidato+final sob
``artifacts/orb_research/<run_id>/`` e apenas imprime a orientacao para o
operador commitar o final manualmente em
``docs/forensics/evidence/orb-reversal-g1/``. Runs existentes com hash
diferente nunca sao sobrescritos (``write_artifact``).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from services.orb_research.anchors import build_anchor_inventory  # noqa: E402
from services.orb_research.artifacts import write_artifact  # noqa: E402
from services.orb_research.calibration import (  # noqa: E402
    calibration_status_from_report,
    run_calibration,
)
from services.orb_research.clock import ny_datetime  # noqa: E402
from services.orb_research.configuration import load_orb_config  # noqa: E402
from services.orb_research.contracts import ASSET_STEMS, OrbExecutionRecord  # noqa: E402
from services.orb_research.datasets import (  # noqa: E402
    audit_csv,
    iter_csv_bars,
    iter_csv_high_low,
)
from services.orb_research.evaluation import (  # noqa: E402
    PRIMARY_CONTRASTS,
    candidate_gate,
    contrast_sensitivities,
    run_contrasts,
)
from services.orb_research.events import (  # noqa: E402
    build_sessions,
    classify_e0,
    has_relevant_window_bar,
)
from services.orb_research.execution import (  # noqa: E402
    CONTRACT_IDS,
    closed_curve_drawdown_r,
    mirror_f1_or15,
    run_contract,
)
from services.orb_research.manifests import (  # noqa: E402
    G0_DECISIONS,
    build_audit_entry,
    build_candidate_manifest,
    build_final_manifest,
    build_replay_inputs,
    validate_final_manifest_for_g2,
    validate_replay_inputs,
)
from services.orb_research.registry import OrbRegistry  # noqa: E402
from services.orb_research.replay import run_oracle_reexec, three_way_replay  # noqa: E402
from services.orb_research.reporting import (  # noqa: E402
    build_g3_report,
    inventory_from_records,
    record_sensitivities,
    temporal_provenance_fields,
)
from services.research.contracts import ResearchError  # noqa: E402

EXIT_OK = 0
EXIT_GATE_BLOCKED = 2
EXIT_INTEGRITY = 3
EXIT_USAGE = 4

_NO_COST_REASON = (
    "no documented cost scenario for this asset/contract/period; net=null"
)
_CONFIG_CODES = {
    "invalid_orb_config",
    "invalid_manifest",
    "invalid_calibration_report",
    "tzdata_missing",
}


# ---------------------------------------------------------------------------
# Parser (erro de uso => exit 4, nao o default 2 do argparse)
# ---------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # noqa: D102 - mapeia uso invalido p/ exit 4
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="orb_research.py",
        description="Laboratorio ORB-fade offline (G1-G3): auditoria, replay, "
        "manifesto em dois estagios, execucao gross e relatorio G3.",
    )
    default_config = str(_REPO_ROOT / "config" / "orb_research_v1.toml")
    default_root = "artifacts/orb_research"
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)

    p = sub.add_parser("audit-csv", help="audita TSV(s) MT5 sintetico(s)/exportado(s)")
    p.add_argument("paths", nargs="+", metavar="PATH", help="TSV(s) a auditar")
    p.set_defaults(handler=_cmd_audit_csv)

    p = sub.add_parser("replay-e0", help="replay E0 em tres vias com oraculo externo")
    p.add_argument("--oracle", required=True, help="script-oraculo (reexecucao)")
    p.add_argument("--preserved-dir", required=True, help="dir. dos artefatos preservados")
    p.add_argument("--data-dir", required=True, help="dir. de dados passado ao oraculo")
    p.add_argument(
        "--csv", dest="csvs", action="append", required=True, metavar="ASSET=PATH",
        help="CSV por ativo para a via nova (repetivel)",
    )
    p.add_argument("--out-dir", default="artifacts/orb_research/replay-e0-out",
                   help="dir. de saida da reexecucao do oraculo")
    p.add_argument("--output", help="escreve o veredito do replay neste JSON")
    p.set_defaults(handler=_cmd_replay_e0)

    p = sub.add_parser("run-g1", help="escreve manifesto candidato + final do run")
    p.add_argument("--run-id", required=True, help="identificador do run")
    p.add_argument("--artifacts-root", default=default_root,
                   help="raiz dos artefatos (default: artifacts/orb_research)")
    p.add_argument("--config", default=default_config, help="TOML do protocolo ORB")
    p.add_argument("--csv", dest="csvs", action="append", required=True,
                   metavar="ASSET=PATH", help="CSV dos 6 ativos (repetivel)")
    p.add_argument("--oracle", required=True, help="script-oraculo registrado no manifesto")
    p.add_argument("--preserved-dir", required=True, help="dir. preservado (rows/report)")
    p.add_argument("--replay-report", required=True,
                   help="JSON de replay-e0; o status e derivado deste artefato")
    p.add_argument("--temporal-evidence", dest="temporal_evidence", action="append",
                   metavar="ASSET=PATH",
                   help="JSON estrito de TemporalEvidence por ativo (repetivel)")
    p.set_defaults(handler=_cmd_run_g1)

    p = sub.add_parser("run-g2", help="valida o manifesto final e executa (gross)")
    p.add_argument("--manifest", required=True, help="manifesto FINAL rastreado/limpo")
    p.add_argument("--repo-root", default=str(_REPO_ROOT),
                   help="raiz do repo git para rastreio/limpeza do manifesto")
    p.add_argument("--run-id", required=True, help="identificador do run G2")
    p.add_argument("--artifacts-root", default=default_root,
                   help="raiz dos artefatos (default: artifacts/orb_research)")
    p.set_defaults(handler=_cmd_run_g2)

    p = sub.add_parser("calibrate", help="calibracao sintetica do bootstrap (cobertura dual)")
    p.add_argument("--config", default=default_config, help="TOML do protocolo ORB")
    p.add_argument("--ext-reps", type=int, default=None,
                   help="replicas externas (smoke); default = config (5000)")
    p.add_argument("--int-reps", type=int, default=None,
                   help="replicas internas (smoke); default = config (2000)")
    p.add_argument("--block-counts", default=None,
                   help="contagens de blocos separadas por virgula (smoke)")
    p.add_argument("--scenarios", default=None,
                   help="cenarios sinteticos separados por virgula (smoke)")
    p.add_argument("--output", help="escreve o relatorio completo neste JSON")
    p.set_defaults(handler=_cmd_calibrate)

    p = sub.add_parser("run-g3", help="relatorio G3 a partir dos artefatos G2 + calibracao")
    p.add_argument("--run-id", required=True, help="run G2 cujos artefatos serao lidos")
    p.add_argument("--artifacts-root", default=default_root,
                   help="raiz dos artefatos (default: artifacts/orb_research)")
    p.add_argument("--calibration", default=None,
                   help="JSON da calibracao (default: <run>/calibration.json)")
    p.add_argument("--manifest", required=True,
                   help="manifesto final (CSVs, relogio, hash)")
    p.add_argument("--repo-root", default=str(_REPO_ROOT),
                   help="raiz do repo git para rastreio/limpeza do manifesto")
    p.add_argument("--reps", type=int, default=None,
                   help="replicas do bootstrap; default = config (10000)")
    p.set_defaults(handler=_cmd_run_g3)
    return parser


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fail_config(message: str):
    raise ResearchError("invalid_orb_config", message)


def _parse_kv(items, *, flag):
    out = {}
    for item in items or ():
        if "=" not in item:
            _fail_config(f"{flag} expects ASSET=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        key, value = key.strip(), value.strip()
        if not key or not value:
            _fail_config(f"{flag} expects non-empty ASSET=VALUE, got {item!r}")
        if key in out:
            _fail_config(f"duplicate key {key!r} in {flag}")
        out[key] = value
    return out


def _json_bytes(payload) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode(
        "utf-8"
    )


def _write_json(path, payload):
    return write_artifact(path, _json_bytes(payload))


def _precheck_no_directory_destinations(paths):
    """Falha antes de qualquer escrita multi-arquivo se um destino nao for
    arquivo regular (ex.: diretorio): evita arquivo parcial irmao gravado."""
    for path in paths:
        target = Path(path)
        if target.exists() and not target.is_file():
            raise ResearchError(
                "artifact_conflict",
                f"destination is not a regular file: {target}",
            )


def _print_json(payload):
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))


def _record_dict(record):
    out = {}
    for f in fields(record):
        value = getattr(record, f.name)
        if isinstance(value, Mapping):
            value = dict(value)
        elif isinstance(value, tuple):
            value = list(value)
        out[f.name] = value
    return out


def _dict_to_record(data):
    names = {f.name for f in fields(OrbExecutionRecord)}
    kwargs = {k: v for k, v in dict(data).items() if k in names}
    if "flags" in kwargs and kwargs["flags"] is not None:
        kwargs["flags"] = dict(kwargs["flags"])
    if kwargs.get("mtm_points") is not None:
        kwargs["mtm_points"] = tuple(kwargs["mtm_points"])
    return OrbExecutionRecord(**kwargs)


def _scenario_for(config, record):
    day = getattr(record, "ny_date", None) or ""
    for scenario in config.documented_costs:
        if getattr(scenario, "asset_id", None) != getattr(record, "asset_id", None):
            continue
        if record.contract_id not in tuple(getattr(scenario, "applies_to", ()) or ()):
            continue
        if str(getattr(scenario, "period_start", "")) <= day <= str(
            getattr(scenario, "period_end", "")
        ):
            return scenario
    return None


def _scenario_for_candidate(config, asset, contract_id):
    for scenario in config.documented_costs:
        if getattr(scenario, "asset_id", None) != asset:
            continue
        if contract_id in tuple(getattr(scenario, "applies_to", ()) or ()):
            return scenario
    return None


def _net_r(record, scenario):
    """Net por record; sem cenario documentado aplicavel => (None, motivo)."""
    if scenario is None:
        return None, _NO_COST_REASON
    if (
        record.status != "filled"
        or record.exit_reason == "end"
        or record.gross_r is None
    ):
        return None, "record_not_closed; net=null"
    total = (
        float(scenario.spread_rt_r)
        + 2.0 * float(scenario.slippage_side_r)
        + float(scenario.commission_rt_r)
        + float(scenario.financing_r)
    )
    unit = getattr(scenario, "unit", None)
    if unit == "R":
        debit = total
    elif unit == "percent_range":
        if (
            record.range_width is None
            or record.initial_risk_distance is None
            or float(record.initial_risk_distance) <= 0
        ):
            return None, "percent_range cost requires range_width and valid risk; net=null"
        debit = total * float(record.range_width) / float(record.initial_risk_distance)
    else:
        _fail_config(f"unsupported documented cost unit {unit!r}")
    return float(record.gross_r) - debit, None


def _sessions_by_asset(csv_files, invalid_ohlc_sessions=()):
    """Reconstroi a coorte G3 aplicando o mesmo ledger de OHLC do G2."""
    declared_invalid = {
        (item["asset"], item["ny_date"]): item
        for item in invalid_ohlc_sessions
    }
    out = {}
    for asset, entry in csv_files.items():
        path = entry["path"] if isinstance(entry, dict) else entry
        invalid_sink = []
        bars = iter_csv_bars(
            path, skip_invalid_ohlc=True, invalid_sink=invalid_sink
        )
        all_sessions = build_sessions(bars)
        for line_no, epoch_utc, detail in invalid_sink:
            ny_date = ny_datetime(epoch_utc).date().isoformat()
            if (asset, ny_date) not in declared_invalid:
                raise ResearchError(
                    "invalid_csv_row",
                    f"{asset} line {line_no}: invalid OHLC outside manifest-declared "
                    f"invalid sessions ({ny_date}): {detail}",
                )
        out[asset] = [
            session
            for session in all_sessions
            if (asset, session.ny_date.isoformat()) not in declared_invalid
        ]
    return out


def _primary_common_reporting_records(records, sessions_by_asset):
    """Filtra metricas descritivas sem descartar o inventario das exclusoes."""
    sessions = {
        (asset, session.ny_date.isoformat()): session
        for asset, asset_sessions in sessions_by_asset.items()
        for session in asset_sessions
    }
    included = []
    excluded = []
    for record in records:
        key = (record.asset_id, record.ny_date)
        session = sessions.get(key)
        if session is not None and session.primary_common and session.ny_date.year in (2024, 2025, 2026):
            included.append(record)
        else:
            excluded.append((record, session))
    reasons = Counter()
    for _record, session in excluded:
        if session is None:
            reason = "missing_session"
        elif session.ny_date.year not in (2024, 2025, 2026):
            reason = "outside_2024_2026"
        elif (
            session.ny_date.weekday() >= 5
            and session.pre_complete
            and session.or15_complete
            and session.post_complete
        ):
            reason = "weekend"
        else:
            reason = "incomplete_or_censored"
        reasons[reason] += 1
    metadata = {
        "name": "primary_common",
        "years": [2024, 2025, 2026],
        "records_total": len(records),
        "records_included": len(included),
        "records_excluded": len(excluded),
        "excluded_by_asset": dict(sorted(Counter(
            str(record.asset_id) for record, _session in excluded
        ).items())),
        "excluded_by_reason": dict(sorted(reasons.items())),
    }
    return included, metadata


def _calibration_payload(report):
    return {
        "ext_reps": report.ext_reps,
        "int_reps": report.int_reps,
        "block_counts": list(report.block_counts),
        "scenarios": list(report.scenarios),
        "seed_namespace": str(report.seed_namespace),
        "status": {
            "status": report.status.status,
            "reasons": list(report.status.reasons),
        },
        "metrics_by_scenario": {
            scenario: {str(b): dict(entry) for b, entry in by_block.items()}
            for scenario, by_block in report.metrics_by_scenario.items()
        },
        "seed_keys": {
            scenario: {purpose: list(keys) for purpose, keys in by_purpose.items()}
            for scenario, by_purpose in report.seed_keys.items()
        },
    }


# ---------------------------------------------------------------------------
# audit-csv
# ---------------------------------------------------------------------------


def _cmd_audit_csv(args) -> int:
    payload = []
    for raw in args.paths:
        audit = audit_csv(raw)
        entry = {"path": str(Path(raw))}
        for f in fields(audit):
            entry[f.name] = getattr(audit, f.name)
        payload.append(entry)
    _print_json(payload)
    if any(not a["header_ok"] or a["rows"] == 0 for a in payload):
        return EXIT_INTEGRITY
    return EXIT_OK


# ---------------------------------------------------------------------------
# replay-e0
# ---------------------------------------------------------------------------


def _diff_payload(diff):
    if diff is None:
        return None
    diffs = list(getattr(diff, "differences", ()) or ())
    return {"count": len(diffs), "differences": diffs[:50]}


def _cmd_replay_e0(args) -> int:
    csv_map = _parse_kv(args.csvs, flag="--csv")
    unknown = [asset for asset in csv_map if asset not in ASSET_STEMS]
    if unknown:
        _fail_config(f"unknown asset(s) in --csv: {unknown}; US100 is forbidden")
    missing = [asset for asset in ASSET_STEMS if asset not in csv_map]
    if missing:
        _fail_config(f"replay-e0 requires the six assets; missing {missing}")
    new_rows = []
    for symbol, path in csv_map.items():
        asset = ASSET_STEMS[symbol]
        # Via nova usa somente high/low, como o oraculo; open/close
        # incoerentes nao impedem a reconciliacao E0 e nao sao corrigidos.
        # O oraculo so cria linha para datas com barra em [08:12, 16:00) NY.
        for session in build_sessions(iter_csv_high_low(path)):
            if not has_relevant_window_bar(session):
                continue
            new_rows.append(
                classify_e0(session, asset=asset, source_file=Path(path).name).to_dict()
            )
    report, rows = run_oracle_reexec(args.oracle, args.data_dir, args.out_dir)
    replay = three_way_replay(args.preserved_dir, (report, rows), new_rows)
    payload = {
        "status": replay.status,
        "inputs": build_replay_inputs(
            csv_files=csv_map,
            oracle_path=args.oracle,
            preserved_dir=args.preserved_dir,
        ),
        "anchor_inventory": build_anchor_inventory(report),
        "missing_artifacts": list(replay.missing_artifacts),
        "differences": {
            "preserved_vs_reexec": _diff_payload(replay.preserved_vs_reexec),
            "preserved_vs_new": _diff_payload(replay.preserved_vs_new),
            "new_vs_reexec": _diff_payload(replay.new_vs_reexec),
        },
    }
    if args.output:
        _write_json(args.output, payload)
    _print_json(payload)
    if replay.status == "matched":
        return EXIT_OK
    if replay.status == "unavailable":
        return EXIT_GATE_BLOCKED
    return EXIT_INTEGRITY  # mismatch / oracle_unreconciled


# ---------------------------------------------------------------------------
# run-g1
# ---------------------------------------------------------------------------


def _cmd_run_g1(args) -> int:
    config = load_orb_config(args.config)
    registry = OrbRegistry.from_config(config)
    csv_map = _parse_kv(args.csvs, flag="--csv")
    unknown = [a for a in csv_map if a not in ASSET_STEMS]
    if unknown:
        _fail_config(f"unknown asset(s) in --csv: {unknown}; US100 is forbidden")
    missing = [a for a in registry.asset_ids if a not in csv_map]
    if missing:
        _fail_config(f"run-g1 requires the six assets; missing {missing}")

    # R2: o replay report precisa apontar para estes CSVs/oraculo/preservados.
    replay_payload = json.loads(Path(args.replay_report).read_text(encoding="utf-8"))
    expected_inputs = build_replay_inputs(
        csv_files=csv_map,
        oracle_path=args.oracle,
        preserved_dir=args.preserved_dir,
    )
    input_problems = validate_replay_inputs(
        replay_payload.get("inputs"),
        csv_entries=expected_inputs["csv_files"],
        oracle_entry=expected_inputs["oracle_script"],
        preserved_entries=expected_inputs["preserved_artifacts"],
    )
    if input_problems:
        raise ResearchError(
            "invalid_manifest",
            "replay report does not match these CSVs/oracle/preserved artifacts: "
            + "; ".join(input_problems),
        )

    # R3: auditoria dos seis arquivos persistida no manifesto.
    csv_audits = {
        asset: build_audit_entry(asset, path) for asset, path in csv_map.items()
    }
    for asset, entry in csv_audits.items():
        if not entry["header_ok"] or entry["rows"] == 0:
            raise ResearchError(
                "invalid_csv_header", f"{asset}: header invalid or no rows"
            )
        if (
            not entry["monotonic"]
            or entry["duplicate_epochs"]
            or entry["unaligned_seconds"]
        ):
            raise ResearchError(
                "invalid_csv_audit",
                f"{asset}: monotonic={entry['monotonic']}, "
                f"duplicate_epochs={entry['duplicate_epochs']}, "
                f"unaligned_seconds={entry['unaligned_seconds']}",
            )

    clock = {asset: "declared_only" for asset in csv_map}
    temporal_evidence = _parse_kv(
        args.temporal_evidence, flag="--temporal-evidence"
    )
    for asset in temporal_evidence:
        if asset not in clock:
            _fail_config(f"--temporal-evidence for asset not in --csv: {asset!r}")

    code_files = sorted((_REPO_ROOT / "services" / "orb_research").rglob("*.py"))
    cli_file = _REPO_ROOT / "tools" / "orb_research.py"
    if cli_file.exists():
        code_files.append(cli_file)
    contrasts = [
        {
            "asset": asset,
            "left": left,
            "right": right,
            "statistic_id": f"{left}-{right}_gross_sl-first_ht",
        }
        for asset in registry.asset_ids
        for left, right in PRIMARY_CONTRASTS
    ]
    candidate = build_candidate_manifest(
        csv_files=csv_map,
        oracle_path=args.oracle,
        preserved_dir=args.preserved_dir,
        config_path=args.config,
        code_files=code_files,
        replay_report_path=args.replay_report,
        temporal_evidence=temporal_evidence,
        source_clock_status=clock,
        decisions=G0_DECISIONS,
        contrasts=contrasts,
        csv_audits=csv_audits,
        anchor_inventory=replay_payload.get("anchor_inventory"),
        replay_inputs=replay_payload.get("inputs"),
        frozen_parameters={
            "pre_start": config.pre_start,
            "pre_end": config.pre_end,
            "or15_start": config.or15_start,
            "or15_end": config.or15_end,
            "buffer_fraction": config.buffer_fraction,
            "cutoff": config.cutoff,
            "horizon": config.horizon,
            "block_weeks": config.block_weeks,
            "replicas": config.replicas,
            "seed_namespace": config.seed_namespace,
            "calibration_ext": config.calibration_ext,
            "calibration_int": config.calibration_int,
            "alpha": config.alpha,
        },
    )
    final = build_final_manifest(candidate)
    run_dir = Path(args.artifacts_root) / args.run_id
    candidate_target = run_dir / "candidate_manifest.json"
    final_target = run_dir / "final_manifest.json"
    _precheck_no_directory_destinations([candidate_target, final_target])
    candidate_path = _write_json(candidate_target, candidate)
    final_path = _write_json(final_target, final)
    print(f"candidate manifest: {candidate_path}")
    print(f"final manifest: {final_path}")
    print(
        "Copy the final manifest to docs/forensics/evidence/orb-reversal-g1/ "
        "and commit it manually (this CLI never commits); only then can "
        "run-g2 validate it as tracked and clean."
    )
    if candidate["e0_replay_status"] in ("mismatch", "oracle_unreconciled"):
        return EXIT_INTEGRITY
    return EXIT_OK


# ---------------------------------------------------------------------------
# run-g2
# ---------------------------------------------------------------------------


def _cmd_run_g2(args) -> int:
    manifest_path = Path(args.manifest)
    repo_root = Path(args.repo_root)
    # Fail-closed: valida ANTES de criar qualquer artefato de trade.
    problems = validate_final_manifest_for_g2(manifest_path, repo_root)
    if problems:
        print("run-g2 blocked: final manifest invalid for G2:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_GATE_BLOCKED

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    config = load_orb_config(manifest["config"]["path"])
    csv_files = manifest["csv_files"]

    records: list[dict] = []
    opportunities: list[dict] = []
    curve_groups: dict[tuple, list] = {}
    declared_invalid = {
        (item["asset"], item["ny_date"]): item
        for item in manifest.get("invalid_ohlc_sessions", [])
    }
    observed_invalid_rows = 0
    for asset, entry in csv_files.items():
        invalid_sink: list = []
        bars = iter_csv_bars(
            entry["path"], skip_invalid_ohlc=True, invalid_sink=invalid_sink
        )
        # Consome o gerador antes de ler o sink: so depois de build_sessions
        # todas as linhas invalidas foram observadas e podem ser reconciliadas
        # com o manifesto. Nenhum trade e produzido antes dessa validacao.
        all_sessions = build_sessions(bars)
        for line_no, epoch_utc, detail in invalid_sink:
            observed_invalid_rows += 1
            ny_date = ny_datetime(epoch_utc).date().isoformat()
            if (asset, ny_date) not in declared_invalid:
                raise ResearchError(
                    "invalid_csv_row",
                    f"{asset} line {line_no}: invalid OHLC outside manifest-declared "
                    f"invalid sessions ({ny_date}): {detail}",
                )
        sessions = [
            session
            for session in all_sessions
            if (asset, session.ny_date.isoformat()) not in declared_invalid
        ]
        for session in sessions:
            curve_cohort = (
                "primary_common"
                if session.primary_common and session.ny_date.year in (2024, 2025, 2026)
                else "outside_primary_common"
            )
            session_records = [
                run_contract(session, cid, asset_id=asset) for cid in CONTRACT_IDS
            ]
            f1_or15 = next(
                r for r in session_records if r.contract_id == "F1-OR15"
            )
            mirror = mirror_f1_or15(f1_or15, session)
            if mirror is not None:
                session_records.append(mirror)
            for record in session_records:
                entry_dict = _record_dict(record)
                scenario = _scenario_for(config, record)
                net_r, net_reason = _net_r(record, scenario)
                entry_dict["net_r"] = net_r
                entry_dict["net_reason"] = net_reason
                entry_dict["cost_scenario_id"] = (
                    scenario.scenario_id if scenario is not None else None
                )
                records.append(entry_dict)
                curve_groups.setdefault(
                    (curve_cohort, asset, record.contract_id), []
                ).append(record)
                if record.status != "filled":
                    opportunities.append(entry_dict)

    curves = {}
    for (cohort, asset, contract_id), group in sorted(curve_groups.items()):
        points = []
        cumulative = 0.0
        for record in group:
            if (
                record.status == "filled"
                and record.exit_reason != "end"
                and record.gross_r is not None
            ):
                cumulative += float(record.gross_r)
                points.append(cumulative)
        curves.setdefault(cohort, {}).setdefault(asset, {})[contract_id] = {
            "closed_points_r": points,
            "dd_closed_trades_r": closed_curve_drawdown_r(group),
        }

    has_costs = bool(config.documented_costs)
    net_field = "per_record_net_r" if has_costs else None
    net_reason = None if has_costs else _NO_COST_REASON
    provenance = temporal_provenance_fields(manifest.get("source_clock_status"))
    trades_payload = {
        "run_id": args.run_id,
        "manifest": str(manifest_path),
        "records": records,
        "net": net_field,
        "net_reason": net_reason,
        **provenance,
    }
    opportunities_payload = {
        "run_id": args.run_id,
        "records": opportunities,
        "net": net_field,
        "net_reason": net_reason,
        **provenance,
    }
    curves_payload = {"cohorts": curves, **provenance}
    invalid_ledger = {
        "run_id": args.run_id,
        "manifest": str(manifest_path),
        "excluded_sessions": sorted(
            declared_invalid.values(), key=lambda item: (item["asset"], item["ny_date"])
        ),
        "observed_invalid_rows": observed_invalid_rows,
        **provenance,
    }
    run_dir = Path(args.artifacts_root) / args.run_id
    # Pre-checa conflitos antes de escrever qualquer arquivo do run.
    planned = [
        (run_dir / "trades.json", trades_payload),
        (run_dir / "opportunities.json", opportunities_payload),
        (run_dir / "curves.json", curves_payload),
        (run_dir / "invalid_sessions.json", invalid_ledger),
    ]
    _precheck_no_directory_destinations([path for path, _payload in planned])
    for path, payload in planned:
        if path.exists() and path.is_file():
            if path.read_bytes() != _json_bytes(payload):
                raise ResearchError(
                    "artifact_conflict",
                    f"refusing to overwrite {path}: existing content differs",
                )
    for path, payload in planned:
        _write_json(path, payload)

    _print_json(
        {
            "run_id": args.run_id,
            "run_dir": str(run_dir),
            "records": len(records),
            "opportunities": len(opportunities),
            "net": net_field,
            "net_reason": net_reason,
        }
    )
    return EXIT_OK


# ---------------------------------------------------------------------------
# calibrate
# ---------------------------------------------------------------------------


def _cmd_calibrate(args) -> int:
    config = load_orb_config(args.config)
    ext_reps = args.ext_reps if args.ext_reps is not None else config.calibration_ext
    int_reps = args.int_reps if args.int_reps is not None else config.calibration_int
    if ext_reps <= 0 or int_reps <= 0:
        _fail_config("--ext-reps/--int-reps must be positive integers")
    block_counts = (5, 13, 26, 52)
    if args.block_counts:
        try:
            block_counts = tuple(
                int(part) for part in args.block_counts.split(",") if part.strip()
            )
        except ValueError:
            _fail_config("--block-counts expects comma-separated integers")
    scenarios = None
    if args.scenarios:
        scenarios = tuple(
            part.strip() for part in args.scenarios.split(",") if part.strip()
        )
    kwargs = {}
    if scenarios is not None:
        kwargs["scenarios"] = scenarios
    report = run_calibration(
        ext_reps=ext_reps,
        int_reps=int_reps,
        block_counts=block_counts,
        seed_namespace=config.seed_namespace,
        **kwargs,
    )
    payload = _calibration_payload(report)
    if args.output:
        _write_json(args.output, payload)
    _print_json(
        {
            "status": report.status.status,
            "reasons": list(report.status.reasons),
            "ext_reps": report.ext_reps,
            "int_reps": report.int_reps,
            "block_counts": list(report.block_counts),
            "scenarios": list(report.scenarios),
        }
    )
    return EXIT_OK


# ---------------------------------------------------------------------------
# run-g3
# ---------------------------------------------------------------------------


def _cmd_run_g3(args) -> int:
    run_dir = Path(args.artifacts_root) / args.run_id
    trades_path = run_dir / "trades.json"
    if not trades_path.exists():
        raise FileNotFoundError(f"G2 trades artifact not found: {trades_path}")
    calibration_path = Path(args.calibration) if args.calibration else (
        run_dir / "calibration.json"
    )
    if not calibration_path.exists():
        raise FileNotFoundError(f"calibration report not found: {calibration_path}")
    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")

    problems = validate_final_manifest_for_g2(manifest_path, Path(args.repo_root))
    if problems:
        print("run-g3 blocked: final manifest invalid for G2:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_GATE_BLOCKED

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cal_payload = json.loads(calibration_path.read_text(encoding="utf-8"))
    config = load_orb_config(manifest["config"]["path"])
    cal_status = calibration_status_from_report(
        cal_payload,
        ext_reps=config.calibration_ext,
        int_reps=config.calibration_int,
        seed_namespace=config.seed_namespace,
    )
    reps = args.reps if args.reps is not None else config.replicas
    if cal_status.calibrated and reps != config.replicas:
        _fail_config(
            f"calibrated G3 requires frozen --reps={config.replicas}, got {reps}"
        )

    trades = json.loads(trades_path.read_text(encoding="utf-8"))
    records = [_dict_to_record(r) for r in trades.get("records", [])]
    csv_files = manifest["csv_files"]
    sessions_by_asset = _sessions_by_asset(
        csv_files, manifest.get("invalid_ohlc_sessions", [])
    )
    assets = list(ASSET_STEMS)
    reporting_records, reporting_cohort = _primary_common_reporting_records(
        records, sessions_by_asset
    )

    contrasts = run_contrasts(
        records,
        sessions_by_asset,
        cal_status,
        assets=assets,
        reps=reps,
        seed_namespace=config.seed_namespace,
        block_weeks=config.block_weeks,
    )
    sensitivities = {
        "contrasts": contrast_sensitivities(
            records,
            sessions_by_asset,
            cal_status,
            assets=assets,
            reps=reps,
            seed_namespace=config.seed_namespace,
        ),
        **record_sensitivities(reporting_records),
    }

    replay_matched = manifest.get("e0_replay_status") == "matched"
    flags = {
        "causality_approved": replay_matched,
        "coverage_approved": replay_matched,
        "execution_approved": True,
        "calendar_unverified": True,
    }
    promoted_in = []
    for asset in assets:
        for contract_id in ("F1-PRE", "F1-OR15"):
            scenario = _scenario_for_candidate(config, asset, contract_id)
            gate = candidate_gate(
                asset=asset,
                contract_id=contract_id,
                records=records,
                sessions=sessions_by_asset[asset],
                contrasts=contrasts,
                calibration_status=cal_status,
                cost_scenario=scenario,
                flags=flags,
                reps=reps,
                seed_namespace=config.seed_namespace,
                block_weeks=config.block_weeks,
            )
            if gate.promoted:
                promoted_in.append(
                    {"asset": gate.asset, "contract_id": gate.contract_id}
                )

    audits = []
    for asset in assets:
        audit = audit_csv(csv_files[asset]["path"])
        entry = {"asset": asset}
        for f in fields(audit):
            entry[f.name] = getattr(audit, f.name)
        audits.append(entry)

    cal_for_report = dict(cal_payload)
    if isinstance(cal_for_report.get("status"), dict):
        nested = cal_for_report["status"]
        cal_for_report["status"] = nested.get("status")
        cal_for_report.setdefault("reasons", nested.get("reasons", []))

    report = build_g3_report(
        manifest=manifest,
        audits=audits,
        replay_status=manifest.get("e0_replay_status"),
        calibration=cal_for_report,
        contrasts=contrasts,
        records=reporting_records,
        sensitivities=sensitivities,
        attempt_inventory=inventory_from_records(records),
        reporting_cohort=reporting_cohort,
        temporal_statuses=manifest.get("source_clock_status"),
        promoted=promoted_in,
        costs_verified=bool(config.documented_costs),
        net_status="verified_documented" if config.documented_costs else "unverified",
        run_id=args.run_id,
    )
    report_path = _write_json(run_dir / "report.json", report)
    print(f"G3 report: {report_path}")
    _print_json(
        {
            "run_id": args.run_id,
            "contrasts": len(report["contrasts"]),
            "promoted": report["promoted"],
            "calibration_status": report["calibration"].get("status"),
            "temporal_provenance": report.get("temporal_provenance"),
        }
    )
    return EXIT_OK


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help(sys.stderr)
        return EXIT_USAGE
    try:
        return int(handler(args))
    except ResearchError as exc:
        print(f"error[{exc.code}]: {exc.message}", file=sys.stderr)
        return EXIT_USAGE if exc.code in _CONFIG_CODES else EXIT_INTEGRITY
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except subprocess.TimeoutExpired as exc:
        print(f"error: oracle timeout: {exc}", file=sys.stderr)
        return EXIT_INTEGRITY
    except subprocess.CalledProcessError as exc:
        print(f"error: external command failed ({exc.returncode}): {exc}", file=sys.stderr)
        return EXIT_INTEGRITY


if __name__ == "__main__":
    raise SystemExit(main())
