"""Extract the data tables from the exported Looker Studio COT pages.

The snapshots in ``pages/COT Data`` are Looker Studio viewer DOM dumps: every
widget is a ``<div class="lego-component ...">`` and every table is a
``table-wrapper`` with ``headerCell`` / ``cell`` divs.  This script walks the
DOM with ``html.parser`` and prints, per page, the text widgets, the control
values and every table row, so the clone's numbers can be diffed against the
reference without eyeballing a 1 MB HTML file.
"""
from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

PAGES_DIR = Path(__file__).resolve().parents[1] / "pages" / "COT Data"


class TableParser(HTMLParser):
    """Collects header labels and row cells for each ``table-wrapper``."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[dict] = []
        self._in_table = 0
        self._current: dict | None = None
        self._in_header_cell = False
        self._in_cell = False
        self._buf: list[str] = []
        self._row: list[str] = []
        self._texts: list[str] = []

    # -- generic helpers ----------------------------------------------------
    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if tag == "table-wrapper":
            self._in_table += 1
            self._current = {"headers": [], "rows": [], "title": attr.get("title")}
            return
        if not self._in_table:
            return
        if "headerCell" in classes:
            self._in_header_cell = True
            self._buf = []
        elif "cell" in classes:
            self._in_cell = True
            self._buf = []
        elif "row" in classes and "index" in " ".join(classes):
            self._row = []

    def handle_endtag(self, tag):
        if tag == "table-wrapper" and self._in_table:
            self._in_table -= 1
            if self._current is not None:
                self.tables.append(self._current)
                self._current = None
            return
        if not self._in_table or self._current is None:
            return
        if tag == "div" and self._in_header_cell:
            text = " ".join("".join(self._buf).split())
            if text:
                self._current["headers"].append(text)
            self._in_header_cell = False
        elif tag == "div" and self._in_cell:
            text = " ".join("".join(self._buf).split())
            self._row.append(text)
            self._in_cell = False

    def handle_data(self, data):
        if self._in_header_cell or self._in_cell:
            self._buf.append(data)


def extract(path: Path) -> dict:
    html = path.read_text(encoding="utf-8", errors="replace")
    # The DOM marks every rendered row with `class="row block-N index-M"`; each
    # cell carries its value in a `<span class=cell-value>`.  A regex over the
    # row blocks is far more robust than tracking div nesting through the
    # viewer's virtualised table markup.
    rows = []
    for block in re.findall(r'<div class="row block-\d+ index-\d+"[^>]*>([\s\S]*?)</div></div>', html):
        cells = re.findall(r'<span class=cell-value[^>]*>(.*?)</span>', block, re.S)
        cells = [re.sub(r"<[^>]+>", "", cell).strip() for cell in cells]
        if cells:
            rows.append(cells)

    headers = re.findall(r'<div class="colName word-wrap" title="([^"]*)"', html)
    if not headers:
        headers = re.findall(r'<div class="colName word-wrap"[^>]*>(.*?)</div>', html, re.S)

    stamps = re.findall(r'<div class=date-text[^>]*>([\s\S]*?)</div>', html)
    stamps = [" ".join(re.sub(r"<[^>]+>", " ", s).split()) for s in stamps]

    titles = re.findall(r'<div _ngcontent-ng-c2804697400 class=ng2-textbox-viewer[^>]*>'
                        r'([\s\S]*?)</div>', html)
    titles = [" ".join(re.sub(r"<[^>]+>", " ", t).split()) for t in titles]

    controls = re.findall(r'<main-section[^>]*aria-label=([^ >]+)[^>]*>([\s\S]*?)</main-section>', html)
    control_values = []
    for label, body in controls:
        text = " ".join(re.sub(r"<[^>]+>", " ", body).split())
        control_values.append({"control": label, "value": text})

    return {
        "file": path.name,
        "titles": titles,
        "date_ranges": stamps,
        "headers": headers,
        "rows": rows,
        "controls": control_values,
    }


def main() -> int:
    out = {"pages": []}
    for path in sorted(PAGES_DIR.glob("*.html")):
        out["pages"].append(extract(path))
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else PAGES_DIR.parents[1] / "fixtures" / "cot_reference" / "pages.json"
    target.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {target} ({len(out['pages'])} pages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
