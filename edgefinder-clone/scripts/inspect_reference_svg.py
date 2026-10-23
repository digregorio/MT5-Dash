"""Print the chart geometry of a reference COT snapshot.

The reference pages are Google-Looker exports: the charts are inline SVG with
absolute pixel coordinates. This helper splits a page on its real charts
(viewBox larger than a 24px icon) and prints each element so the clone can be
rebuilt at the same coordinates instead of eyeballed.

Usage:
    py scripts/inspect_reference_svg.py latest
    py scripts/inspect_reference_svg.py history --chart 1 --limit 40
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import sys

PAGES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pages", "COT Data")


def chart_svgs(html: str) -> list[tuple[str, str]]:
    charts = []
    for match in re.finditer(r"<svg([^>]*)>(.*?)</svg>", html, re.S):
        attrs, body = match.group(1), match.group(2)
        if 'viewBox="0 0 24 24"' in attrs or "svgicon" in attrs:
            continue
        charts.append((re.sub(r"\s+", " ", attrs).strip(), body))
    return charts


def attrs_of(tag: str) -> dict[str, str]:
    found = {}
    for name, value in re.findall(r"([\w:-]+)=(\"[^\"]*\"|'[^']*'|[^\s>]+)", tag):
        found[name] = value.strip("\"'")
    return found


def elements(body: str):
    for match in re.finditer(r"<(rect|text|line|path|polyline|circle)\b([^>]*)>(?:\s*([^<]*))?", body):
        tag, raw, content = match.group(1), match.group(2), match.group(3)
        attrs = attrs_of(f"{tag} {raw}")
        content = (content or "").replace("&amp;", "&").strip()
        yield tag, attrs, content


def fmt(attrs: dict[str, str], keys: tuple[str, ...]) -> str:
    return " ".join(f"{key}={attrs[key]}" for key in keys if key in attrs)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("page")
    parser.add_argument("--chart", type=int, default=None, help="1-based chart index")
    parser.add_argument("--limit", type=int, default=0, help="max elements per chart (0 = all)")
    args = parser.parse_args()

    matches = [path for path in glob.glob(os.path.join(PAGES, "*.html")) if args.page.lower() in os.path.basename(path).lower()]
    if not matches:
        print(f"no page matching {args.page!r}", file=sys.stderr)
        return 1
    html = open(matches[0], encoding="utf-8").read()
    charts = chart_svgs(html)
    print(f"{os.path.basename(matches[0])}: {len(charts)} charts")
    for index, (attrs, body) in enumerate(charts, start=1):
        if args.chart and index != args.chart:
            continue
        print(f"\n== chart {index}: {attrs}")
        shown = 0
        for tag, el, content in elements(body):
            if tag == "rect" and el.get("fill-opacity") == "0" and el.get("fill") == "#ffffff":
                continue
            if tag == "rect" and el.get("stroke") == "none" and el.get("fill") == "#ffffff":
                continue
            if tag == "text" and el.get("fill-opacity") == "0":
                continue
            keys = ("x", "y", "width", "height", "x1", "x2", "y1", "y2", "fill", "stroke", "stroke-width", "font-size", "text-anchor", "d", "points", "r")
            line = f"{tag:9} {fmt(el, keys)}"
            if content:
                line += f" | {content}"
            print(line)
            shown += 1
            if args.limit and shown >= args.limit:
                print("  …")
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
