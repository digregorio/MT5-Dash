"""Manifesto ORB em dois estagios e validacao fail-closed para G2 (T4).

``build_candidate_manifest`` registra hashes (SHA-256) dos CSVs sinteticos/
reais por ativo, do script-oraculo, dos artefatos preservados
(``daily_event_rows.csv``/``report.json``), do codigo, da config, versoes
(Python/NumPy/tzdata), ``e0_replay_status``, ``source_clock_status`` por
ativo, decisoes E3-E6/E8 verbatim, os 18 contrastes e parametros
congelados, alem de ``oracle_metadata_errata``. No schema v2, cada entrada
declara ``hash_basis``: codigo/config/oraculo usam ``text_lf`` (UTF-8 com
newlines universalmente canonicalizados), enquanto dados e artefatos usam
``raw_bytes``. Manifestos v1 sem a marca conservam exclusivamente a semantica
historica de bytes crus; nao sao reinterpretados como texto.

``build_final_manifest`` promove candidato a final (somente a marca de
estagio muda; todo o restante e preservado verbatim).

``validate_final_manifest_for_g2`` e fail-closed: exige manifesto final,
rastreado no Git (``git -C <repo> ls-files --error-unmatch -- <manifest>``)
e limpo **apenas quanto ao manifesto** (``git -C <repo> status --porcelain
-- <manifest>`` vazio; sujeira alheia nao bloqueia), hashes conferindo com
os arquivos atuais (paths absolutos registrados, recomputados em disco),
``e0_replay_status == "matched"`` (sem ``oracle_unreconciled``), nenhum
``source_clock_status == "contradicted"``, ``oracle_metadata_errata`` igual
a constante ``ORACLE_METADATA_ERRATA``, secoes esperadas presentes e
entradas (inclusive ``outputs``, quando presente) com ``path``/``sha256``.
``source_clock_status`` malformado (string solta ou valor nao-str) tambem
bloqueia. Retorna a lista de problemas (vazia = valido para G2). A CLI nunca
commita automaticamente.
"""
from __future__ import annotations

import copy
import hashlib
import json
import platform
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import fields
from pathlib import Path

from services.orb_research.anchors import (
    build_anchor_inventory,
    validate_anchor_inventory,
)
from services.orb_research.contracts import ASSET_STEMS, TemporalEvidence
from services.orb_research.datasets import audit_csv, sha256_file
from services.orb_research.reporting import (
    classify_temporal_status,
    temporal_provenance_fields,
)
from services.research.contracts import ResearchError

__all__ = [
    "G0_DECISIONS",
    "ORACLE_METADATA_ERRATA",
    "build_candidate_manifest",
    "build_final_manifest",
    "build_replay_inputs",
    "validate_final_manifest_for_g2",
]

G0_DECISIONS = {
    "E3": (
        "o buffer contínuo é comparado ao OHLC na mesma unidade nativa do export "
        "(pontos/ticks/currency conforme o feed); nenhuma conversão adicional é "
        "aplicada. O modelo contínuo usa comparação direta na unidade declarada."
    ),
    "E4": (
        "toque é **inclusivo** (`low <= stop` para stop de compra, `high >= target` "
        "para alvo de compra; análogo para venda). Igualdade exata conta como toque. "
        "Mesma M1 com ambos SL e TP tocados permanece `sl_first`."
    ),
    "E5": (
        "cenário net base documentado com spread round-trip, slippage por lado, "
        "comissão round-trip e financiamento em R fixo ou % da amplitude conforme "
        "fonte; grade hipotética em débitos de R (0/0,05/0,10/0,20 R) é suplementar "
        "e descritiva. O cenário primário é o documentado; a grade em R é sensibilidade."
    ),
    "E6": (
        "`insufficient_blocks` em qualquer ano necessário (ex.: 2026) bloqueia o IC "
        "daquele ano e propaga-se ao IC combinado. O gate `ci_net_2026` falha se 2026 "
        "tiver `insufficient_blocks`, independentemente de 2024/25. Menos de 13 blocos "
        "não vaziosos gera `small_block_count` e bloqueia inferência para gate."
    ),
    "E8": (
        "taxa principal = `R/(R+F)` sobre desfechos conhecidos; "
        "`intrabar_order_unknown` (U) permanece no denominador total para limites "
        "`[R/(R+F+U), (R+U)/(R+F+U)]` publicados separadamente. Censura antes/depois "
        "do trigger em tabela própria, fora da taxa."
    ),
}

ORACLE_METADATA_ERRATA = (
    "Oracle metadata (report protocol) describes the opposite touch as "
    "inclusive (low <= range_low after an up trigger / high >= range_high "
    "after a down trigger), while the oracle code uses strict violations "
    "(high > range_high / low < range_low, and E0's opposite is likewise "
    "strict). Errata preserved verbatim: the oracle is not corrected here; "
    "E0-strict (same_trigger_bar_v1) is a separate definition."
)


def _sha256_text_lf_file(path) -> str:
    """SHA-256 de texto UTF-8 apos universal newlines canonicalizar para LF."""
    with open(path, encoding="utf-8", newline=None) as handle:
        canonical = handle.read().encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _entry(path, *, hash_basis: str = "raw_bytes") -> dict:
    p = Path(path)
    digest = (
        _sha256_text_lf_file(p)
        if hash_basis == "text_lf"
        else sha256_file(p)
    )
    return {
        "path": str(p.resolve()),
        "sha256": digest,
        "hash_basis": hash_basis,
    }


def _read_json_object(path, label):
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, Mapping):
        raise ResearchError("invalid_manifest", f"{label} must be a JSON object")
    return payload


def _replay_status(path) -> str:
    status = _read_json_object(path, "replay report").get("status")
    if status not in ("matched", "mismatch", "oracle_unreconciled", "unavailable"):
        raise ResearchError(
            "invalid_manifest", f"replay report status missing/invalid: {status!r}"
        )
    return status


def _load_temporal_evidence(path) -> TemporalEvidence:
    payload = _read_json_object(path, "temporal evidence")
    names = {field.name for field in fields(TemporalEvidence)}
    keys = set(payload)
    if keys != names:
        missing = sorted(names - keys)
        extra = sorted(keys - names)
        raise ResearchError(
            "invalid_manifest",
            f"temporal evidence keys mismatch: missing={missing}, extra={extra}",
        )
    try:
        return TemporalEvidence(**payload)
    except (TypeError, ValueError) as exc:
        raise ResearchError("invalid_manifest", f"invalid temporal evidence: {exc}") from exc


def _versions() -> dict:
    try:
        import numpy

        numpy_version = str(numpy.__version__)
    except Exception:  # pragma: no cover - ambiente sem numpy
        numpy_version = "unavailable"
    try:
        from services.orb_research.clock import tzdata_version

        tz_version = tzdata_version()
    except Exception:  # pragma: no cover - ambiente sem tzdata
        tz_version = "unavailable"
    return {
        "python": platform.python_version(),
        "numpy": numpy_version,
        "tzdata": tz_version,
    }


def build_audit_entry(asset, path) -> dict:
    """Auditoria serializavel de um CSV, incluindo datas NY com OHLC invalido."""
    audit = audit_csv(path)
    entry = {"asset": str(asset), "path": str(Path(path).resolve())}
    for field_def in fields(audit):
        entry[field_def.name] = getattr(audit, field_def.name)
    return entry


def invalid_ohlc_sessions_from_audits(audits) -> list[dict]:
    """Sessoes NY que precisam ser excluidas da execucao por OHLC invalido."""
    sessions: list[dict] = []
    if not isinstance(audits, Mapping):
        return sessions
    for asset, entry in audits.items():
        if not isinstance(entry, Mapping):
            continue
        dates = entry.get("bad_ohlc_ny_dates") or {}
        if not isinstance(dates, Mapping):
            continue
        for ny_date, count in sorted(dates.items()):
            sessions.append(
                {"asset": str(asset), "ny_date": str(ny_date), "bad_rows": int(count)}
            )
    return sessions


def build_replay_inputs(*, csv_files, oracle_path, preserved_dir) -> dict:
    """Hashes que vinculam o replay E0 aos CSVs e ao oraculo efetivamente usados."""
    csv_entries = {str(k): _entry(v) for k, v in dict(csv_files).items()}
    preserved = Path(preserved_dir)
    return {
        "csv_files": csv_entries,
        "oracle_script": _entry(oracle_path, hash_basis="text_lf"),
        "preserved_artifacts": {
            name: _entry(preserved / name)
            for name in ("daily_event_rows.csv", "report.json")
        },
    }


def _fallback_anchor_inventory() -> dict:
    return {
        asset: {
            "asset": asset,
            "source_file": None,
            "status": "not_applicable" if asset == "BTCUSD" else "not_available",
            "source": "manifest:no_anchor_report",
            "coverage": {
                "expected": 0,
                "found": 0,
                "missing": [],
                "found_targets": {},
            },
        }
        for asset in ASSET_STEMS
    }


def _replay_payload(path) -> dict:
    payload = _read_json_object(path, "replay report")
    status = payload.get("status")
    if status not in ("matched", "mismatch", "oracle_unreconciled", "unavailable"):
        raise ResearchError(
            "invalid_manifest", f"replay report status missing/invalid: {status!r}"
        )
    return payload


def validate_replay_inputs(report_inputs, *, csv_entries, oracle_entry, preserved_entries) -> list[str]:
    """Compara os hashes do replay com as entradas do manifesto (fail-closed)."""
    problems: list[str] = []
    if not isinstance(report_inputs, Mapping):
        return ["replay_inputs_missing_or_invalid"]
    reported_csv = report_inputs.get("csv_files")
    if not isinstance(reported_csv, Mapping):
        problems.append("replay_inputs.csv_files_missing")
        reported_csv = {}
    if set(reported_csv) != set(ASSET_STEMS):
        problems.append(
            "replay_inputs.csv_files_assets_mismatch:"
            f"missing={sorted(set(ASSET_STEMS) - set(reported_csv))}, "
            f"extra={sorted(set(reported_csv) - set(ASSET_STEMS))}"
        )
    for asset in ASSET_STEMS:
        reported = reported_csv.get(asset)
        expected = csv_entries.get(asset) if isinstance(csv_entries, Mapping) else None
        if not isinstance(reported, Mapping) or not isinstance(expected, Mapping):
            problems.append(f"replay_inputs.csv_files.{asset}_missing")
            continue
        if reported.get("sha256") != expected.get("sha256"):
            problems.append(f"replay_inputs.csv_files.{asset}_hash_mismatch")
    reported_oracle = report_inputs.get("oracle_script")
    if not isinstance(reported_oracle, Mapping) or not isinstance(oracle_entry, Mapping):
        problems.append("replay_inputs.oracle_script_missing")
    elif reported_oracle.get("sha256") != oracle_entry.get("sha256"):
        problems.append("replay_inputs.oracle_script_hash_mismatch")
    reported_preserved = report_inputs.get("preserved_artifacts")
    if not isinstance(reported_preserved, Mapping):
        problems.append("replay_inputs.preserved_artifacts_missing")
        reported_preserved = {}
    for name in ("daily_event_rows.csv", "report.json"):
        reported = reported_preserved.get(name)
        expected = (
            preserved_entries.get(name) if isinstance(preserved_entries, Mapping) else None
        )
        if not isinstance(reported, Mapping) or not isinstance(expected, Mapping):
            problems.append(f"replay_inputs.preserved_artifacts.{name}_missing")
        elif reported.get("sha256") != expected.get("sha256"):
            problems.append(f"replay_inputs.preserved_artifacts.{name}_hash_mismatch")
    return problems


def build_candidate_manifest(
    *,
    csv_files,
    oracle_path,
    preserved_dir,
    config_path,
    code_files: Iterable = (),
    e0_replay_status: str = "unavailable",
    source_clock_status: Mapping | None = None,
    replay_report_path=None,
    temporal_evidence: Mapping | None = None,
    decisions: Mapping | None = None,
    contrasts: Iterable | None = None,
    frozen_parameters: Mapping | None = None,
    csv_audits: Mapping | None = None,
    anchor_inventory: Mapping | None = None,
    replay_inputs: Mapping | None = None,
    extra: Mapping | None = None,
) -> dict:
    """Constroi o manifesto candidato (estagio 1) com hashes recomputados.

    ``csv_files``: mapping ativo -> path (preferido) ou iteravel de paths
    (chave = nome do arquivo). ``code_files``: iteravel de paths de codigo.
    ``csv_audits``/``anchor_inventory``/``replay_inputs`` sao persistidos
    verbatim quando fornecidos; sem eles, auditoria e hashes sao recomputados
    e o inventario de ancoras cai para ``not_available``/``not_applicable``
    (nunca promove relogio por omissao).
    """
    preserved_dir = Path(preserved_dir)
    if isinstance(csv_files, Mapping):
        csv_entries = {str(k): _entry(v) for k, v in csv_files.items()}
        csv_paths = {str(k): v for k, v in csv_files.items()}
    else:
        csv_paths = {Path(p).name: p for p in csv_files}
        csv_entries = {key: _entry(p) for key, p in csv_paths.items()}
    code_entries = [_entry(p, hash_basis="text_lf") for p in code_files]
    code_entries.sort(key=lambda e: e["path"])

    replay_payload = None
    if replay_report_path is not None:
        replay_payload = _replay_payload(replay_report_path)
        e0_replay_status = replay_payload["status"]
    clock = dict(source_clock_status or {})
    temporal_entries = {}
    for asset, path in dict(temporal_evidence or {}).items():
        evidence = _load_temporal_evidence(path)
        temporal_entries[str(asset)] = _entry(path)
        clock[str(asset)] = classify_temporal_status(evidence)

    audit_entries = (
        copy.deepcopy(dict(csv_audits))
        if csv_audits is not None
        else {
            asset: build_audit_entry(asset, path)
            for asset, path in sorted(csv_paths.items())
        }
    )
    invalid_sessions = invalid_ohlc_sessions_from_audits(audit_entries)
    if anchor_inventory is not None:
        anchors = copy.deepcopy(dict(anchor_inventory))
    elif isinstance(replay_payload, Mapping) and isinstance(
        replay_payload.get("anchor_inventory"), Mapping
    ):
        anchors = copy.deepcopy(dict(replay_payload["anchor_inventory"]))
    else:
        anchors = _fallback_anchor_inventory()
    inputs = (
        copy.deepcopy(dict(replay_inputs))
        if replay_inputs is not None
        else build_replay_inputs(
            csv_files=csv_paths,
            oracle_path=oracle_path,
            preserved_dir=preserved_dir,
        )
    )

    manifest: dict = {
        "schema_version": 2,
        "manifest_stage": "candidate",
        "csv_files": csv_entries,
        "oracle_script": _entry(oracle_path, hash_basis="text_lf"),
        "preserved_artifacts": {
            "daily_event_rows.csv": _entry(preserved_dir / "daily_event_rows.csv"),
            "report.json": _entry(preserved_dir / "report.json"),
        },
        "code_files": code_entries,
        "config": _entry(config_path, hash_basis="text_lf"),
        "versions": _versions(),
        "e0_replay_status": e0_replay_status,
        "source_clock_status": clock,
        "temporal_evidence": temporal_entries,
        "oracle_metadata_errata": ORACLE_METADATA_ERRATA,
        "decisions": copy.deepcopy(dict(decisions or {})),
        "contrasts": copy.deepcopy(list(contrasts or [])) if contrasts is not None else [],
        "frozen_parameters": copy.deepcopy(dict(frozen_parameters or {})),
        "csv_audits": audit_entries,
        "invalid_ohlc_sessions": invalid_sessions,
        "anchor_inventory": anchors,
        "replay_inputs": inputs,
    }
    manifest.update(temporal_provenance_fields(clock))
    if replay_report_path is not None:
        manifest["replay_report"] = _entry(replay_report_path)
    if extra:
        manifest.update(copy.deepcopy(dict(extra)))
    return manifest


def build_final_manifest(candidate: Mapping) -> dict:
    """Promove um manifesto candidato a final (estagio 2, verbatim)."""
    if not isinstance(candidate, Mapping):
        raise ResearchError("invalid_manifest", "candidate manifest must be a mapping")
    stage = candidate.get("manifest_stage", candidate.get("stage"))
    if stage not in (None, "candidate"):
        raise ResearchError(
            "invalid_manifest", f"candidate manifest stage must be 'candidate', got {stage!r}"
        )
    final = copy.deepcopy(dict(candidate))
    final["manifest_stage"] = "final"
    if "stage" in final:
        final["stage"] = "final"
    return final


def _validate_hash_entry(label, entry, entries, problems, *, schema_version):
    """Valida path/hash e a semantica declarada para essa entrada."""
    if not isinstance(entry, Mapping):
        problems.append(f"{label}_invalid_entry:{entry!r}")
        return
    path = entry.get("path")
    sha256 = entry.get("sha256")
    valid = True
    if not isinstance(path, (str, Path)) or not str(path):
        problems.append(f"{label}_missing_path")
        valid = False
    if not isinstance(sha256, str) or not sha256:
        problems.append(f"{label}_missing_sha256")
        valid = False

    text_section = label == "config" or label == "oracle_script" or label.startswith("code_files")
    expected_basis = "text_lf" if schema_version == 2 and text_section else "raw_bytes"
    basis = entry.get("hash_basis")
    if basis is None:
        if schema_version == 2:
            problems.append(f"{label}_missing_hash_basis")
            valid = False
        basis = "raw_bytes"  # v1 historico: nunca reinterpretar como texto.
    elif not isinstance(basis, str) or basis not in {"raw_bytes", "text_lf"}:
        problems.append(f"{label}_invalid_hash_basis:{basis!r}")
        valid = False
    if basis != expected_basis:
        problems.append(
            f"{label}_hash_basis_mismatch:{basis!r} != {expected_basis!r}"
        )
        valid = False
    if valid:
        entries.append((label, str(path), sha256, basis))


def _collect_hash_entries(manifest: Mapping):
    """Coleta (rotulo, path, sha256) validos e problemas fail-closed (C2).

    Secao esperada ausente/vazia (``csv_files``, ``preserved_artifacts``,
    ``oracle_script``, ``config``) e problema; entrada presente sem
    ``path``/``sha256`` e problema (nunca ignorada). ``outputs``, quando
    presente, tem path/sha256 validados como as demais secoes.
    """
    entries: list[tuple[str, str, str, str]] = []
    problems: list[str] = []
    schema_version = manifest.get("schema_version", 1)

    def emit(label, entry):
        _validate_hash_entry(
            label, entry, entries, problems, schema_version=schema_version
        )

    csv_files = manifest.get("csv_files")
    if not csv_files:
        problems.append("csv_files_missing_or_empty")
    elif isinstance(csv_files, Mapping):
        if set(csv_files) != set(ASSET_STEMS):
            problems.append(
                "csv_files_assets_mismatch:"
                f"missing={sorted(set(ASSET_STEMS) - set(csv_files))}, "
                f"extra={sorted(set(csv_files) - set(ASSET_STEMS))}"
            )
        for key, entry in csv_files.items():
            emit(f"csv_files.{key}", entry)
    else:
        problems.append(f"csv_files_invalid:{type(csv_files).__name__}")

    preserved = manifest.get("preserved_artifacts")
    if not preserved:
        problems.append("preserved_artifacts_missing_or_empty")
    elif isinstance(preserved, Mapping):
        for key, entry in preserved.items():
            emit(f"preserved_artifacts.{key}", entry)
    else:
        problems.append(f"preserved_artifacts_invalid:{type(preserved).__name__}")

    for section in ("oracle_script", "config", "replay_report"):
        value = manifest.get(section)
        if not value:
            problems.append(f"{section}_missing_or_empty")
        elif isinstance(value, Mapping):
            emit(section, value)
        else:
            problems.append(f"{section}_invalid:{type(value).__name__}")

    code_files = manifest.get("code_files")
    if not code_files:
        problems.append("code_files_missing_or_empty")
        code_files = []
    if isinstance(code_files, Mapping):
        for path, digest in code_files.items():
            emit(f"code_files:{path}", {"path": path, "sha256": digest})
    elif isinstance(code_files, (list, tuple)):
        for i, entry in enumerate(code_files):
            emit(f"code_files[{i}]", entry)
    elif code_files:
        problems.append(f"code_files_invalid:{type(code_files).__name__}")

    if "temporal_evidence" in manifest:
        temporal = manifest.get("temporal_evidence")
        if isinstance(temporal, Mapping):
            for key, entry in temporal.items():
                emit(f"temporal_evidence.{key}", entry)
        else:
            problems.append(
                f"temporal_evidence_invalid:{type(temporal).__name__}"
            )

    if "outputs" in manifest:
        outputs = manifest.get("outputs")
        if outputs:
            if isinstance(outputs, Mapping):
                if "path" in outputs or "sha256" in outputs:
                    emit("outputs", outputs)
                else:
                    for key, entry in outputs.items():
                        emit(f"outputs.{key}", entry)
            elif isinstance(outputs, (list, tuple)):
                for i, entry in enumerate(outputs):
                    emit(f"outputs[{i}]", entry)
            else:
                problems.append(f"outputs_invalid:{type(outputs).__name__}")

    return entries, problems


def _hash_entries(manifest: Mapping):
    """Itera (rotulo, path, sha256, hash_basis) so das entradas validas."""
    entries, _problems = _collect_hash_entries(manifest)
    yield from entries


def _git(repo_root, args: list[str]):
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
    )


def _validate_csv_audits(manifest: Mapping) -> list[str]:
    """R3: auditoria dos seis CSVs persistida e revalidada no gate de G2."""
    problems: list[str] = []
    audits = manifest.get("csv_audits")
    if not isinstance(audits, Mapping):
        return ["csv_audits_missing_or_invalid"]
    if set(audits) != set(ASSET_STEMS):
        problems.append(
            "csv_audits_assets_mismatch:"
            f"missing={sorted(set(ASSET_STEMS) - set(audits))}, "
            f"extra={sorted(set(audits) - set(ASSET_STEMS))}"
        )
    csv_entries = manifest.get("csv_files")
    csv_entries = csv_entries if isinstance(csv_entries, Mapping) else {}
    invalid = manifest.get("invalid_ohlc_sessions")
    declared_invalid: set[tuple[str, str]] = set()
    if invalid is None:
        invalid = []
    if not isinstance(invalid, list):
        problems.append(f"invalid_ohlc_sessions_invalid:{type(invalid).__name__}")
        invalid = []
    for item in invalid:
        if not isinstance(item, Mapping):
            problems.append(f"invalid_ohlc_sessions_invalid_entry:{item!r}")
            continue
        asset = item.get("asset")
        ny_date = item.get("ny_date")
        if not isinstance(asset, str) or not isinstance(ny_date, str):
            problems.append(f"invalid_ohlc_sessions_invalid_entry:{item!r}")
            continue
        declared_invalid.add((asset, ny_date))

    for asset, entry in audits.items():
        if asset not in ASSET_STEMS:
            continue
        if not isinstance(entry, Mapping):
            problems.append(f"csv_audits.{asset}_invalid_entry")
            continue
        if entry.get("asset") != asset:
            problems.append(f"csv_audits.{asset}_asset_mismatch")
        if entry.get("header_ok") is not True:
            problems.append(f"csv_audits.{asset}_header_invalid")
        rows = entry.get("rows")
        if not isinstance(rows, int) or isinstance(rows, bool) or rows <= 0:
            problems.append(f"csv_audits.{asset}_rows_invalid:{rows!r}")
        if entry.get("monotonic") is not True:
            problems.append(f"csv_audits.{asset}_not_monotonic")
        duplicates = entry.get("duplicate_epochs")
        if not isinstance(duplicates, int) or isinstance(duplicates, bool) or duplicates != 0:
            problems.append(f"csv_audits.{asset}_duplicate_epochs:{duplicates!r}")
        unaligned = entry.get("unaligned_seconds")
        if not isinstance(unaligned, int) or isinstance(unaligned, bool) or unaligned != 0:
            problems.append(f"csv_audits.{asset}_unaligned_seconds:{unaligned!r}")
        csv_entry = csv_entries.get(asset)
        if not isinstance(csv_entry, Mapping):
            problems.append(f"csv_audits.{asset}_missing_csv_entry")
        else:
            if entry.get("sha256") != csv_entry.get("sha256"):
                problems.append(f"csv_audits.{asset}_hash_mismatch")
            path = entry.get("path")
            if not isinstance(path, (str, Path)) or not str(path):
                problems.append(f"csv_audits.{asset}_missing_path")
            elif str(Path(path).resolve()) != str(Path(str(csv_entry.get("path"))).resolve()):
                problems.append(f"csv_audits.{asset}_path_mismatch")
        bad_ohlc = entry.get("bad_ohlc")
        dates = entry.get("bad_ohlc_ny_dates") or {}
        if not isinstance(bad_ohlc, int) or isinstance(bad_ohlc, bool) or bad_ohlc < 0:
            problems.append(f"csv_audits.{asset}_bad_ohlc_invalid:{bad_ohlc!r}")
            continue
        if not isinstance(dates, Mapping):
            problems.append(f"csv_audits.{asset}_bad_ohlc_ny_dates_invalid")
            continue
        try:
            declared_bad = sum(int(v) for v in dates.values())
        except (TypeError, ValueError):
            problems.append(f"csv_audits.{asset}_bad_ohlc_ny_dates_invalid_value")
            declared_bad = None
        if declared_bad is not None and declared_bad != bad_ohlc:
            problems.append(f"csv_audits.{asset}_bad_ohlc_ny_dates_sum_mismatch")
        for ny_date in dates:
            if (asset, str(ny_date)) not in declared_invalid:
                problems.append(
                    f"invalid_ohlc_sessions_missing:{asset}:{ny_date}"
                )
        if bad_ohlc == 0 and dates:
            problems.append(f"csv_audits.{asset}_bad_ohlc_ny_dates_unexpected")

    for asset, ny_date in sorted(declared_invalid):
        if asset not in ASSET_STEMS:
            problems.append(f"invalid_ohlc_sessions_unknown_asset:{asset}")
            continue
        entry = audits.get(asset)
        dates = entry.get("bad_ohlc_ny_dates") if isinstance(entry, Mapping) else None
        if not isinstance(dates, Mapping) or ny_date not in dates:
            problems.append(f"invalid_ohlc_sessions_not_audited:{asset}:{ny_date}")
    return problems


def validate_final_manifest_for_g2(manifest_path, repo_root) -> list[str]:
    """Valida o manifesto final para G2; retorna problemas (vazia = ok).

    Fail-closed: arquivo ausente/invalido, estagio nao-final, ``e0`` nao
    matched, relogio contraditado ou malformado, errata divergente, secao
    esperada ausente/vazia, entrada sem path/sha256, ``outputs`` com hash
    divergente, nao rastreado no Git, manifesto sujo (porcelain escopado ao
    manifesto) ou hash divergente bloqueiam G2.
    """
    problems: list[str] = []
    manifest_path = Path(manifest_path)
    repo_root = Path(repo_root)

    if not manifest_path.exists():
        return [f"manifest_missing:{manifest_path}"]
    try:
        with open(manifest_path, encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        return [f"manifest_invalid:{exc}"]
    if not isinstance(manifest, Mapping):
        return ["manifest_invalid:not a JSON object"]

    schema_version = manifest.get("schema_version", 1)
    if schema_version not in (1, 2):
        problems.append(f"manifest_schema_version_unsupported:{schema_version!r}")

    stage = manifest.get("manifest_stage", manifest.get("stage"))
    if stage != "final":
        problems.append(f"manifest_not_final:{stage!r}")

    e0_status = manifest.get("e0_replay_status")
    if e0_status != "matched":
        problems.append(f"e0_replay_status:{e0_status!r} != 'matched'")

    replay_report = manifest.get("replay_report")
    if isinstance(replay_report, Mapping):
        replay_path = replay_report.get("path")
        if isinstance(replay_path, (str, Path)) and str(replay_path) and Path(replay_path).exists():
            try:
                report_payload = _replay_payload(replay_path)
            except (ResearchError, OSError, json.JSONDecodeError) as exc:
                detail = exc.message if isinstance(exc, ResearchError) else str(exc)
                problems.append(f"replay_report_status_invalid:{detail}")
            else:
                report_status = report_payload["status"]
                if report_status != e0_status:
                    problems.append(
                        "replay_report_status_mismatch:"
                        f"manifest={e0_status!r}, report={report_status!r}"
                    )
                # R2: o replay precisa ter sido produzido dos MESMOS CSVs,
                # oraculo e artefatos preservados registrados no manifesto.
                # v1 preserva a semantica historica (sem inputs/auditorias).
                if schema_version == 2:
                    problems.extend(
                        validate_replay_inputs(
                            report_payload.get("inputs"),
                            csv_entries=manifest.get("csv_files"),
                            oracle_entry=manifest.get("oracle_script"),
                            preserved_entries=manifest.get("preserved_artifacts"),
                        )
                    )
                    problems.extend(
                        validate_replay_inputs(
                            manifest.get("replay_inputs"),
                            csv_entries=manifest.get("csv_files"),
                            oracle_entry=manifest.get("oracle_script"),
                            preserved_entries=manifest.get("preserved_artifacts"),
                        )
                    )

    if schema_version == 2:
        problems.extend(_validate_csv_audits(manifest))

        inventory = manifest.get("anchor_inventory")
        if not inventory:
            problems.append("anchor_inventory_missing_or_empty")
        else:
            problems.extend(validate_anchor_inventory(inventory))

        expected_provenance = temporal_provenance_fields(
            manifest.get("source_clock_status")
            if isinstance(manifest.get("source_clock_status"), Mapping)
            else {}
        )
        for key, value in expected_provenance.items():
            if manifest.get(key) != value:
                problems.append(f"{key}_mismatch")
        if not expected_provenance:
            for key in ("temporal_provenance", "temporal_provenance_note"):
                if key in manifest:
                    problems.append(f"{key}_unexpected")

    if manifest.get("decisions") != G0_DECISIONS:
        problems.append("decisions_mismatch: != G0_DECISIONS")

    # C2(a): errata ausente ou divergente da constante bloqueia G2.
    if manifest.get("oracle_metadata_errata") != ORACLE_METADATA_ERRATA:
        problems.append(
            "oracle_metadata_errata_mismatch: != ORACLE_METADATA_ERRATA"
        )

    # I1: forma malformada (string solta ou valor nao-str) e problema
    # fail-closed, verificado antes do scan de contradicted.
    clock_status = manifest.get("source_clock_status")
    temporal_entries = manifest.get("temporal_evidence", {})
    if not isinstance(clock_status, Mapping):
        problems.append(f"source_clock_status_malformed:{clock_status!r}")
    else:
        if set(clock_status) != set(ASSET_STEMS):
            problems.append(
                "source_clock_status_assets_mismatch:"
                f"missing={sorted(set(ASSET_STEMS) - set(clock_status))}, "
                f"extra={sorted(set(clock_status) - set(ASSET_STEMS))}"
            )
        for asset, status in clock_status.items():
            if not isinstance(status, str):
                problems.append(
                    f"source_clock_status_malformed:{asset}={status!r}"
                )
                continue
            if status not in {
                "declared_only",
                "independently_verified",
                "contradicted",
            }:
                problems.append(f"source_clock_status_unknown:{asset}={status!r}")
            if status == "contradicted":
                problems.append(f"source_clock_status.contradicted:{asset}")
            if status == "independently_verified" and (
                not isinstance(temporal_entries, Mapping)
                or asset not in temporal_entries
            ):
                problems.append(f"temporal_evidence_missing:{asset}")

    if isinstance(temporal_entries, Mapping):
        for asset, entry in temporal_entries.items():
            if asset not in ASSET_STEMS:
                problems.append(f"temporal_evidence_unknown_asset:{asset}")
            if not isinstance(entry, Mapping):
                continue
            evidence_path = entry.get("path")
            if not (
                isinstance(evidence_path, (str, Path))
                and str(evidence_path)
                and Path(evidence_path).exists()
            ):
                continue
            try:
                evidence = _load_temporal_evidence(evidence_path)
                classified = classify_temporal_status(evidence)
            except (ResearchError, OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
                detail = exc.message if isinstance(exc, ResearchError) else str(exc)
                problems.append(f"temporal_evidence.{asset}_invalid:{detail}")
                continue
            declared = clock_status.get(asset) if isinstance(clock_status, Mapping) else None
            if declared != classified:
                problems.append(
                    f"temporal_evidence.{asset}_classification_mismatch:"
                    f"manifest={declared!r}, evidence={classified!r}"
                )

    # Git: rastreado + limpo apenas quanto ao manifesto (porcelain escopado).
    try:
        rel = manifest_path.resolve().relative_to(repo_root.resolve())
        scoped = rel.as_posix()
    except ValueError:
        scoped = str(manifest_path)
    try:
        tracked = _git(repo_root, ["ls-files", "--error-unmatch", "--", scoped])
    except FileNotFoundError:
        problems.append("git_unavailable:git executable not found")
        tracked = None
    if tracked is not None and tracked.returncode != 0:
        problems.append(f"manifest_not_tracked:{scoped}")
    try:
        status = _git(repo_root, ["status", "--porcelain", "--", scoped])
    except FileNotFoundError:
        status = None
    if status is not None and status.returncode == 0 and status.stdout.strip():
        problems.append(f"manifest_dirty:{scoped}")
    elif status is not None and status.returncode != 0:
        problems.append(f"manifest_git_status_failed:{status.stderr.strip()}")

    hash_entries, hash_problems = _collect_hash_entries(manifest)
    problems.extend(hash_problems)
    for label, path_str, expected, hash_basis in hash_entries:
        path = Path(path_str)
        if not path.exists():
            problems.append(f"{label}_missing:{path_str}")
            continue
        try:
            actual = (
                _sha256_text_lf_file(path)
                if hash_basis == "text_lf"
                else sha256_file(path)
            )
        except UnicodeDecodeError:
            problems.append(f"{label}_invalid_utf8:{path_str}")
            continue
        if actual != expected:
            problems.append(f"{label}_hash_mismatch:{path_str}")

    return problems
