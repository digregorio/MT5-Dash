"""Decode the reference charts' inline SVGs into numbers.

The three chart pages (History / Velocity / Trends) are Looker charts rendered
as inline SVG in the exported DOM: bars are ``<rect>``s, lines are ``<path>``s
with the series colour, and the axis labels are ``<text>`` elements. Reading
that geometry back gives the exact numbers the reference displays, which is the
only way to verify the clone's derived columns against the original pages.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

PAGES = Path(__file__).resolve().parents[1] / "pages" / "COT Data"


def page(name: str) -> str:
    for path in PAGES.glob("*.html"):
        if name in path.name:
            return path.read_text(encoding="utf-8", errors="replace")
    raise FileNotFoundError(name)


def chart_svg(html: str, width: int) -> str:
    start = html.find(f"<svg width={width} ")
    if start < 0:
        raise ValueError("chart svg not found")
    end = html.find("</svg>", start)
    return html[start:end]


def texts(svg: str) -> list[dict]:
    out = []
    for attrs, body in re.findall(r"<text([^>]*)>([^<]*)</text>", svg):
        out.append({
            "x": float(re.search(r"x=([\d.]+)", attrs).group(1)),
            "y": float(re.search(r"y=([\d.]+)", attrs).group(1)),
            "size": float(re.search(r"font-size=([\d.]+)", attrs).group(1)),
            "text": body.strip(),
        })
    return out


def rects(svg: str) -> list[dict]:
    out = []
    for tag in re.findall(r"<rect[^>]*>", svg):
        get = lambda key, default=None: (re.search(rf"{key}=([^\s>]+)", tag) or [None, default])[1]
        fill = get("fill", "none")
        out.append({
            "x": float(get("x", 0)),
            "y": float(get("y", 0)),
            "w": float(get("width", 0)),
            "h": float(get("height", 0)),
            "fill": fill,
            "opacity": float(get("fill-opacity", 1)),
        })
    return out


def paths(svg: str) -> list[dict]:
    out = []
    for tag in re.findall(r"<path[^>]*>", svg):
        d = re.search(r"d=([^\s>]+)", tag)
        stroke = re.search(r"stroke=(#?\w+)", tag)
        width = re.search(r"stroke-width=([\d.]+)", tag)
        if not d:
            continue
        out.append({"d": d.group(1), "stroke": stroke.group(1) if stroke else None,
                    "width": float(width.group(1)) if width else None})
    return out


def linear(points: list[tuple[float, float]]) -> tuple[float, float]:
    """Fit value = a + b * pixel from two axis ticks."""
    (p1, v1), (p2, v2) = points
    b = (v2 - v1) / (p2 - p1)
    return v1 - b * p1, b


def tick_centre(tick: dict) -> float:
    """The gridline a tick label marks: its drawn centre, not its baseline.

    The chart centres the digits on the gridline, so the text baseline sits
    half a cap-height below it (0.35 em for Roboto). Reading the baseline
    instead shifts a y-fit by that amount — 8.4 px at font 24, which is 1.48
    p.p. on the COT Trends axis and a constant offset on every decoded point.
    """
    return tick["y"] - 0.35 * tick["size"]


def decode_velocity() -> list[dict]:
    html = page("COT Velocity")
    panels = []
    # Three panels of 472x774, laid out at left 92 / 565 / 1036.
    for match in re.finditer(r"<svg width=472 height=774", html):
        svg = html[match.start(): html.find("</svg>", match.start())]
        all_text = texts(svg)
        labels = [t for t in all_text if t["x"] < 90 and 40 < t["y"] < 740]
        axis = [t for t in all_text if t["y"] > 740 and t["text"].endswith("%")]
        ticks = [(t["x"], float(t["text"].rstrip("%"))) for t in axis]
        ticks.sort()
        a, b = linear(ticks[:2])
        title = next(t["text"] for t in all_text if t["y"] < 40)
        zero_x = next(t["x"] for t in axis if t["text"] == "0%")
        # Each panel carries its own series colour (weekly red, monthly grey,
        # quarterly blue); the legend swatch is the first 32x16 rect.
        swatch = next(r for r in rects(svg) if r["w"] == 32 and r["h"] == 16
                      and r["fill"] not in ("#ffffff", "none"))
        bars = [r for r in rects(svg) if r["h"] >= 20 and r["w"] > 0
                and r["fill"] == swatch["fill"] and 40 < r["y"] < 740]
        values = []
        for label, bar in zip(labels, bars):
            # Bars grow from the zero baseline: positives to the right, negatives
            # to the left, so the sign comes from which side of the baseline the
            # far edge sits on.
            edge = bar["x"] + bar["w"] if abs(bar["x"] - zero_x) <= 1.5 else bar["x"]
            value = (edge - zero_x) * b
            values.append({"symbol": label["text"], "value": round(value, 2),
                           "x": bar["x"], "w": bar["w"]})
        panels.append({"title": title, "color": swatch["fill"],
                       "axis": [t["text"] for t in axis],
                       "pct_per_px": round(b, 4), "values": values})
    return panels


def decode_history() -> dict:
    html = page("COT Data History")
    svg = chart_svg(html, 1494)
    txt = texts(svg)
    left = {t["text"]: t["y"] for t in txt if t["text"].endswith("%")}
    right = {t["text"]: t["y"] for t in txt if re.fullmatch(r"[\d.]+K", t["text"])}
    dates = [t for t in txt if re.fullmatch(r"\d+/\d+/\d+", t["text"])]
    y0 = left["0%"]
    y100 = left["100%"]
    a, b = linear([(y0, 0.0), (y100, 100.0)])
    bars = [r for r in rects(svg) if r["fill"] in ("#3f48cc", "#ee6262")]
    line = next((p for p in paths(svg) if p["stroke"] and p["stroke"].lower() == "#ffff00"
                 and p["width"] == 4), None)
    points = []
    if line:
        coords = re.findall(r"([\d.]+),([\d.]+)", line["d"])
        points = [(float(x), float(y)) for x, y in coords]
    return {
        "y_left": {"0%": y0, "100%": y100},
        "y_right": {k: v for k, v in right.items()},
        "dates": [{"x": t["x"], "text": t["text"]} for t in dates],
        "bars": len(bars),
        "bar_rects": bars[:6],
        "long_pct_line_points": len(points),
        "long_pct_first": points[:3],
        "long_pct_last": points[-3:],
        "line_scale": {"intercept": a, "per_px": b},
    }


def decode_trends() -> dict:
    html = page("COT Trends")
    svg = chart_svg(html, 1401)
    txt = texts(svg)
    left = {t["text"]: t for t in txt if t["text"].endswith("%")}
    a, b = linear([(tick_centre(left["0%"]), 0.0), (tick_centre(left["100%"]), 100.0)])
    # Legend colours live in the first group's <path> swatches, one per series.
    legend = re.findall(r"<g column-id=([^ >]+)><rect[^>]*></rect><g><text[^>]*>([^<]+)</text>"
                        r"</g><path d=[^ ]+ stroke=(#[0-9a-fA-F]+)", svg)
    series = [{"column": c, "label": l, "color": col} for c, l, col in legend]
    # The x axis prints a date every four days (Jul 31 .. Oct 15), so label
    # position maps linearly back to a date.
    ticks = sorted((t["x"], t["text"]) for t in txt if re.fullmatch(r"[A-Z][a-z]{2} \d+", t["text"]))
    (x0, label0), (x1, label1) = (ticks[0][0], ticks[0][1]), (ticks[-1][0], ticks[-1][1])
    day0 = datetime.strptime(f"{label0} 2026", "%b %d %Y").date()
    days_per_px = (datetime.strptime(f"{label1} 2026", "%b %d %Y").date() - day0).days / (x1 - x0)

    def date_at(x: float) -> str:
        return (day0 + timedelta(days=round((x - x0) * days_per_px))).isoformat()

    lines = []
    for item in series:
        colour = item["color"]
        path = next((p for p in paths(svg) if p["stroke"] and p["stroke"].lower() == colour.lower()
                     and p["width"] == 3 and p["d"].startswith("M") and "," in p["d"]
                     and p["d"].count(",") > 10), None)
        if not path:
            continue
        coords = [(float(x), float(y)) for x, y in re.findall(r"([\d.]+),([\d.]+)", path["d"])]
        # Each line is a right-angle step through the 12 weekly points: the 23
        # vertices pair up as horizontal segments (2k, 2k+1) with vertical
        # jumps (2k+1, 2k+2), so the even vertices are the weekly points
        # themselves and the odd ones are the segment corners.
        if len(coords) != 23:
            raise SystemExit(f"trends: {item['label']} has {len(coords)} vertices, expected 23")
        for k in range(11):
            if coords[2 * k][1] != coords[2 * k + 1][1] or coords[2 * k + 1][0] != coords[2 * k + 2][0]:
                raise SystemExit(f"trends: {item['label']} is not a right-angle step line")
        lines.append({
            "label": item["label"],
            "color": colour,
            "points": len(coords),
            "values": [round(a + b * y, 2) for _, y in coords],
            "weekly": [
                {"date": date_at(x), "value": round(a + b * y, 2)}
                for x, y in coords[::2]
            ],
        })
    dates = [t for t in txt if re.fullmatch(r"[A-Z][a-z]{2} \d+", t["text"])]
    return {"series": series, "lines": lines, "x_ticks": [d["text"] for d in dates],
            "y_scale": {"intercept": a, "per_px": b}}


def main() -> int:
    out = {
        "velocity": decode_velocity(),
        "history": decode_history(),
        "trends": decode_trends(),
    }
    target = Path(__file__).resolve().parents[1] / "fixtures" / "cot_reference" / "charts.json"
    target.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
