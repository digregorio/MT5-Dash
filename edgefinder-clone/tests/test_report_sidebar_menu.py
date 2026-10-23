"""The sidebar must separate the Economic Data pages the way the dashboard does.

The reference menu keeps one parent ("Economic Data") with five sections nested
under it, and "Market Spreads" beside it at the top level.  This test reads that
structure from the captured HTML (not from a hand-written expectation) and
compares it with the rendered sidebar, so a page moved to the wrong section or
listed twice fails here.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_report_sidebar.mjs"
PAGES = ROOT / "pages" / "Economic Data"
# The US Housing snapshot has all five sections expanded, so the capture shows
# every section and every page of the parent group.
GROUP_SNAPSHOT = sorted((PAGES / "US Housing Data").glob("*.html"))[0]
SPREADS_SNAPSHOT = sorted((PAGES / "Market Spreads").glob("*.html"))[0]


@pytest.fixture(scope="module")
def sidebar():
    node = shutil.which("node")
    assert node, "node is required to render the sidebar (frontend toolchain missing)"
    completed = subprocess.run(
        [node, str(SCRIPT), "nfp"], cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _nav_rows(path: Path) -> list[tuple[str, str, int]]:
    """``(kind, label, indent)`` in document order from a captured sidebar."""
    text = path.read_text(encoding="utf-8")
    start = text.find("<xap-nav-group")
    assert start >= 0, path
    rows = []
    for part in re.split(r"(?=<xap-nav-(?:group|link)\b)", text[start:start + 400000]):
        kind = re.match(r"<xap-nav-(group|link)\b", part)
        label = re.search(r'aria-label="([^"]*)"', part)
        if not kind or not label:
            continue
        padding = re.search(r"padding-left:(\d+)px", part)
        rows.append((kind.group(1), html.unescape(label.group(1)),
                     int(padding.group(1)) if padding else 0))
    return rows


def _capture(path: Path, root_label: str) -> tuple[list[tuple[int, str]], dict[str, str]]:
    """The captured subtree as ``(depth, label)`` rows, plus group kinds."""
    rows = _nav_rows(path)
    start = next(i for i, (kind, label, _) in enumerate(rows)
                 if kind == "group" and label == root_label)
    root_indent = rows[start][2]
    tree: list[tuple[int, str]] = [(0, root_label)]
    kinds: dict[str, str] = {root_label: "group"}
    for kind, label, indent in rows[start + 1:]:
        if indent <= root_indent:
            break
        tree.append((1 if indent == root_indent + 40 else 2, label))
        kinds[label] = kind
    return tree, kinds


def _clone(tree: list[dict], root_label: str) -> tuple[list[tuple[int, str]], dict[str, str]]:
    entry = next(node for node in tree if node["label"] == root_label)
    rows: list[tuple[int, str]] = [(0, entry["label"])]
    kinds: dict[str, str] = {entry["label"]: "group"}
    for child in entry["children"]:
        if child["kind"] == "group":
            rows.append((1, child["label"]))
            kinds[child["label"]] = "group"
            for leaf in child["children"]:
                rows.append((2, leaf["label"]))
                kinds[leaf["label"]] = "link"
        else:
            rows.append((1, child["label"]))
            kinds[child["label"]] = "link"
    return rows, kinds


def test_the_economic_data_sections_are_nested_as_in_the_dashboard(sidebar):
    captured, captured_kinds = _capture(GROUP_SNAPSHOT, "Economic Data")
    clone, clone_kinds = _clone(sidebar["tree"], "Economic Data")

    # The index route is this build's own overview page; it is the only entry
    # the reference does not have, and it sits above the five sections.
    assert clone[1] == (1, "Economic Data Index")
    clone = [clone[0]] + clone[2:]
    clone_kinds.pop("Economic Data Index")
    assert clone == captured

    # Every captured section is a collapsible group at depth 1 and every page a
    # link at depth 2 -- the nesting the dashboard uses.
    for depth, label in captured[1:]:
        assert clone_kinds[label] == captured_kinds[label], (depth, label)


def test_market_spreads_stays_beside_economic_data(sidebar):
    assert _clone(sidebar["tree"], "Market Spreads") == _capture(SPREADS_SNAPSHOT, "Market Spreads")


def test_the_shared_group_order_matches_the_dashboard(sidebar):
    captured = [label for kind, label, indent in _nav_rows(GROUP_SNAPSHOT) if kind == "group" and indent == 0]
    clone = [node["label"] for node in sidebar["tree"]]
    shared = [label for label in captured if label in clone]
    assert [label for label in clone if label in shared] == shared


def test_the_nested_pages_render_at_the_third_level(sidebar):
    # Five nested sections plus the index and 23 captured pages.
    assert sidebar["nestedSections"] == 5
    assert sidebar["nestedItems"] == 23
    assert sidebar["activeLabel"] == "NFP (USA)"
    assert 'class="report-nav-item child nested active " aria-current="page"' in sidebar["html"]
