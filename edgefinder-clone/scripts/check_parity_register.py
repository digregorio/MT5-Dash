"""Verify that ``docs/PARITY_REGISTER.md`` still describes the whole app.

The register is the single status document for parity with the reference
platform. A document that silently misses a page is worse than no document, so
this checker fails when:

* a snapshot in ``pages/`` has no ``REF-xx`` row;
* a page declared in ``src/components/utils.js`` (or a legacy alias) is not
  mentioned in any route cell;
* a Dados/Layout/Método code is outside the P1..P5 taxonomy;
* a ``D-xx`` divergence is cited but not defined in the divergence table;
* a section-1 prose count (page total, ``N arquivos → N páginas únicas``, the
  ``N páginas auditadas`` header, the section-3 header) disagrees with the REF
  table or the files actually in ``pages/``;
* the section-1 dimension summary (Dados/Layout/Método) disagrees with the live
  P1..P5 tally computed from the REF table, or its figures do not sum to the
  page count;
* a divergence class used in a D-row is not declared in the section-5 legend.

It is deliberately a documentation check, not a data test: the data itself is
locked by the family-specific parity tests named in the register.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "docs" / "PARITY_REGISTER.md"
PAGES_DIR = ROOT / "pages"
UTILS = ROOT / "src" / "components" / "utils.js"

STATUS_CODES = {"P1", "P2", "P3", "P4", "P5"}
LEGACY_ALIASES = {"setups", "history", "ideas", "cot", "heatmap", "methodology", "health"}
SNAPSHOT_NAME = re.compile(r"›\s*(.+?)\s*\(\d{2}_\d{2}_\d{4}")
# One capture was saved without the browser's date stamp in its filename.  It is
# listed explicitly so a stray HTML file can never be mistaken for a page.
UNSTAMPED_SNAPSHOTS = {"Scenario Backtests.html": "Scenario Backtests"}


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _reference_rows(text: str) -> list[dict[str, str]]:
    rows = []
    for line in text.splitlines():
        if not line.startswith("| REF-"):
            continue
        cells = _cells(line)
        if len(cells) < 9:
            raise ValueError(f"malformed REF row: {line}")
        rows.append({
            "id": cells[0],
            "page": cells[1],
            "route": cells[3],
            "data": cells[4],
            "layout": cells[5],
            "method": cells[6],
            "divergences": cells[8],
        })
    return rows


def _divergence_ids(text: str) -> set[str]:
    ids = set()
    for line in text.splitlines():
        if not line.startswith("| D-"):
            continue
        cells = _cells(line)
        if cells:
            ids.add(cells[0])
    return ids


def _dimension_tally(rows: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    """Count P1..P5 per dimension straight from the REF table."""
    tally = {dim: {code: 0 for code in STATUS_CODES} for dim in ("data", "layout", "method")}
    for row in rows:
        for dim in ("data", "layout", "method"):
            code = row[dim]
            if code in STATUS_CODES:
                tally[dim][code] += 1
    return tally


# Section-1 prose: the dimension summary table (Dados / Layout / Método rows).
_PROSE_DIM = {"Dados": "data", "Layout": "layout", "Método": "method"}
_PROSE_DIM_ROW = re.compile(
    r"^\|\s*\*\*(Dados|Layout|Método)\*\*\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|"
)
# Counts that must equal the number of reference rows.
_PROSE_UNIQUE = re.compile(r"(\d+)\s+arquivos\s*(?:→|->)\s*(\d+)\s+páginas únicas")
_PROSE_AUDITED = re.compile(r"\((\d+)\s+páginas auditadas\)")
_SECTION3_HEADER = re.compile(r"Páginas com referência atual \((\d+)\)")


def _prose_dimension_rows(text: str) -> dict[str, tuple[int, ...]]:
    """The P1..P5 figures as written in the section-1 prose table."""
    found: dict[str, tuple[int, ...]] = {}
    for line in text.splitlines():
        match = _PROSE_DIM_ROW.match(line)
        if match:
            found[_PROSE_DIM[match.group(1)]] = tuple(int(match.group(i)) for i in range(2, 7))
    return found


def _declared_divergence_classes(text: str) -> set[str]:
    """Class names declared in the section-5 legend (``Classes: **FONTE** …``)."""
    block = text.split("## 5.", 1)[-1]
    intro = block.split("| ID |", 1)[0]
    anchor = intro.find("Classes:")
    if anchor == -1:
        return set()
    return set(re.findall(r"\*\*([A-ZÇÃÁÂÉÊÍÓÔÕÚÜ ]+?)\*\*", intro[anchor:]))


def _used_divergence_classes(text: str) -> set[str]:
    """Class tokens used in the Classe column of every D-row (``A + B`` split)."""
    used: set[str] = set()
    for line in text.splitlines():
        if not line.startswith("| D-"):
            continue
        cells = _cells(line)
        if len(cells) < 2:
            continue
        for token in cells[1].split("+"):
            token = token.strip()
            if token:
                used.add(token)
    return used


def _snapshot_pages() -> set[str]:
    names = set()
    for path in PAGES_DIR.rglob("*.html"):
        match = SNAPSHOT_NAME.search(path.name)
        if match:
            names.add(match.group(1))
        elif path.name in UNSTAMPED_SNAPSHOTS:
            names.add(UNSTAMPED_SNAPSHOTS[path.name])
    return names


def _report_pages() -> list[str]:
    text = UTILS.read_text(encoding="utf-8")
    block = text.split("export const REPORT_PAGES = {", 1)[1].split("\n};", 1)[0]
    return re.findall(r"^\s{2}'?([a-z0-9-]+)'?:\s*\{", block, re.M)


def check() -> list[str]:
    errors: list[str] = []
    text = REGISTER.read_text(encoding="utf-8")
    rows = _reference_rows(text)

    # 1. Status taxonomy and unique reference rows.
    seen_pages: set[str] = set()
    for row in rows:
        for dimension in ("data", "layout", "method"):
            if row[dimension] not in STATUS_CODES:
                errors.append(f"{row['id']}: invalid {dimension} code {row[dimension]!r}")
        if row["page"] in seen_pages:
            errors.append(f"{row['id']}: duplicate reference page {row['page']!r}")
        seen_pages.add(row["page"])

    # 2. Every current snapshot is registered, and no row is invented.
    snapshots = _snapshot_pages()
    missing = sorted(snapshots - seen_pages)
    extra = sorted(seen_pages - snapshots)
    if missing:
        errors.append("snapshots not registered in REF table: " + ", ".join(missing))
    if extra:
        errors.append("REF rows without a current snapshot: " + ", ".join(extra))

    # 3. Every frontend page key (and legacy alias) is documented by route.
    documented_pages: set[str] = set()
    for match in re.finditer(r"\?page=([a-z0-9-]+)", text):
        documented_pages.add(match.group(1))
    expected = set(_report_pages()) | LEGACY_ALIASES
    undocumented = sorted(expected - documented_pages)
    if undocumented:
        errors.append("pages with no route in the register: " + ", ".join(undocumented))

    # 4. Every cited divergence exists in the divergence table.
    defined = _divergence_ids(text)
    cited = set(re.findall(r"\bD-\d{2}\b", text))
    unknown = sorted(cited - defined)
    if unknown:
        errors.append("divergences cited but not defined: " + ", ".join(unknown))

    # 5. Section-1 prose counts must match the REF table, not drift from it.
    page_count = len(rows)
    for label, pattern in (
        ("section-3 header", _SECTION3_HEADER),
        ("dimension-summary header", _PROSE_AUDITED),
    ):
        match = pattern.search(text)
        if match is None:
            errors.append(f"{label}: page count sentence not found")
        elif int(match.group(1)) != page_count:
            errors.append(f"{label}: says {match.group(1)} pages, REF table has {page_count}")

    unique = _PROSE_UNIQUE.search(text)
    if unique is None:
        errors.append("corpus count sentence ('N arquivos → N páginas únicas') not found")
    else:
        files, pages = int(unique.group(1)), int(unique.group(2))
        if pages != page_count:
            errors.append(f"corpus prose: says {pages} unique pages, REF table has {page_count}")
        snapshot_files = len(list(PAGES_DIR.rglob("*.html")))
        if files != snapshot_files:
            errors.append(f"corpus prose: says {files} files, pages/ holds {snapshot_files} .html")

    # 6. The section-1 dimension table must equal the live P1..P5 tally.
    tally = _dimension_tally(rows)
    prose = _prose_dimension_rows(text)
    order = ("P1", "P2", "P3", "P4", "P5")
    for dim, label in (("data", "Dados"), ("layout", "Layout"), ("method", "Método")):
        written = prose.get(dim)
        if written is None:
            errors.append(f"dimension table: row {label!r} not found")
            continue
        actual = tuple(tally[dim][code] for code in order)
        if written != actual:
            errors.append(
                f"dimension table {label}: prose {written} != REF tally {actual} ({'/'.join(order)})"
            )
        if sum(written) != page_count:
            errors.append(
                f"dimension table {label}: figures sum to {sum(written)}, expected {page_count}"
            )

    # 7. Every divergence class used in a D-row is declared in the legend.
    declared_classes = _declared_divergence_classes(text)
    used_classes = _used_divergence_classes(text)
    undeclared = sorted(used_classes - declared_classes)
    if undeclared:
        errors.append("divergence classes used but not declared in the legend: " + ", ".join(undeclared))

    return errors


def main() -> int:
    errors = check()
    if errors:
        print("PARITY REGISTER: FAILED")
        for error in errors:
            print(f" - {error}")
        return 1
    text = REGISTER.read_text(encoding="utf-8")
    print(
        "PARITY REGISTER: OK "
        f"({len(_reference_rows(text))} reference pages, "
        f"{len(_snapshot_pages())} snapshots, "
        f"{len(_report_pages())} frontend pages)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
