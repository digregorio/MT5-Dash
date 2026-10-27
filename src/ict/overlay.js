// Series primitive that draws ICT context on a lightweight-charts candlestick series:
// killzone bands and zone boxes under the candles, liquidity lines, the position tool and
// labels above them. Times are real UTC epoch seconds; a time between two bars (or past the
// last one) is placed by interpolating bar indexes, so boxes can end at any moment.

function bisectRight(arr, x) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] <= x) lo = mid + 1; else hi = mid; }
  return lo;
}

class OverlayView {
  constructor(source, z) { this.source = source; this.z = z; }
  zOrder() { return this.z; }
  renderer() {
    return { draw: target => target.useMediaCoordinateSpace(({ context, mediaSize }) => this.source.draw(context, mediaSize, this.z)) };
  }
}

export class IctOverlay {
  constructor() {
    this.times = [];
    this.barSeconds = 900;
    this.shapes = { bands: [], boxes: [], lines: [], labels: [] };
    this.views = [new OverlayView(this, 'bottom'), new OverlayView(this, 'top')];
    this.chart = null; this.series = null; this.request = null;
  }

  attached({ chart, series, requestUpdate }) { this.chart = chart; this.series = series; this.request = requestUpdate; }
  detached() { this.chart = null; this.series = null; this.request = null; }
  paneViews() { return this.views; }
  updateAllViews() {}

  setData(times, barSeconds, shapes) {
    this.times = times;
    this.barSeconds = barSeconds || 900;
    this.shapes = { bands: [], boxes: [], lines: [], labels: [], ...shapes };
    this.request?.();
  }

  x(t) {
    if (!this.chart || t == null || !this.times.length) return null;
    const times = this.times;
    let logical;
    if (t <= times[0]) logical = (t - times[0]) / this.barSeconds;
    else if (t >= times[times.length - 1]) logical = times.length - 1 + (t - times[times.length - 1]) / this.barSeconds;
    else {
      const i = bisectRight(times, t) - 1;
      const span = times[i + 1] - times[i];
      logical = i + (span > 0 ? Math.min(1, (t - times[i]) / Math.min(span, this.barSeconds)) : 0);
    }
    return this.chart.timeScale().logicalToCoordinate(logical);
  }

  y(price) { return this.series && Number.isFinite(price) ? this.series.priceToCoordinate(price) : null; }

  draw(ctx, size, z) {
    const { bands, boxes, lines, labels } = this.shapes;
    ctx.save();
    if (z === 'bottom') {
      for (const b of bands) {
        const x1 = this.x(b.from), x2 = this.x(b.to);
        if (x1 == null || x2 == null || x2 < 0 || x1 > size.width) continue;
        ctx.fillStyle = b.fill;
        ctx.fillRect(x1, 0, Math.max(1, x2 - x1), size.height);
        if (b.label) {
          ctx.font = '10px ui-monospace, Consolas, monospace';
          if (ctx.measureText(b.label).width + 8 <= x2 - x1) {      // only where the band is wide enough to read
            ctx.fillStyle = b.text || 'rgba(170,183,191,.75)';
            ctx.fillText(b.label, Math.max(2, x1 + 4), 13);
          }
        }
      }
      for (const b of boxes) {
        const x1 = this.x(b.from), x2 = this.x(b.to), y1 = this.y(b.top), y2 = this.y(b.bottom);
        if ([x1, x2, y1, y2].some(v => v == null)) continue;
        const left = Math.min(x1, x2), top = Math.min(y1, y2), w = Math.max(2, Math.abs(x2 - x1)), h = Math.max(1, Math.abs(y2 - y1));
        ctx.fillStyle = b.fill;
        ctx.fillRect(left, top, w, h);
        if (b.stroke) {
          ctx.strokeStyle = b.stroke;
          ctx.lineWidth = b.width || 1;
          ctx.setLineDash(b.dash || []);
          ctx.strokeRect(left + 0.5, top + 0.5, w - 1, h - 1);
          ctx.setLineDash([]);
        }
        if (b.label) {
          ctx.fillStyle = b.text || '#dce6ea';
          ctx.font = '10px ui-monospace, Consolas, monospace';
          ctx.fillText(b.label, left + 4, b.labelBottom ? top + h - 4 : top + 12);
        }
      }
    } else {
      const taken = [];                      // baselines already used: close levels stack instead of overprinting
      for (const l of lines) {
        const y = this.y(l.price);
        if (y == null) continue;
        const x1 = l.from != null ? this.x(l.from) : 0;
        const x2 = l.to != null ? this.x(l.to) : size.width;
        if (x1 == null || x2 == null) continue;
        ctx.strokeStyle = l.color;
        ctx.lineWidth = l.width || 1;
        ctx.setLineDash(l.dash || []);
        ctx.beginPath();
        ctx.moveTo(Math.max(0, x1), Math.round(y) + 0.5);
        ctx.lineTo(Math.min(size.width, x2), Math.round(y) + 0.5);
        ctx.stroke();
        ctx.setLineDash([]);
        if (l.label) {
          ctx.font = '10px ui-monospace, Consolas, monospace';
          const w = ctx.measureText(l.label).width;
          const lx = Math.min(size.width - w - 6, Math.max(2, (l.labelAt === 'start' ? x1 + 4 : x2 - w - 6)));
          let ly = y - 3;
          for (const d of [0, -13, 13, -26, 26, -39, 39]) {
            const candidate = Math.max(12, Math.min(size.height - 2, y - 3 + d));
            if (!taken.some(v => Math.abs(v - candidate) < 12)) { ly = candidate; break; }
          }
          taken.push(ly);
          ctx.fillStyle = 'rgba(8,13,18,.78)';
          ctx.fillRect(lx - 3, ly - 10, w + 6, 13);
          ctx.fillStyle = l.color;
          ctx.fillText(l.label, lx, ly);
        }
      }
      for (const t of labels) {
        const x = this.x(t.time), y = this.y(t.price);
        if (x == null || y == null) continue;
        ctx.font = t.font || '11px ui-monospace, Consolas, monospace';
        const w = ctx.measureText(t.text).width;
        ctx.fillStyle = t.background || 'rgba(8,13,18,.82)';
        ctx.fillRect(x + 4, y - 15, w + 8, 16);
        ctx.fillStyle = t.color || '#edf3f5';
        ctx.fillText(t.text, x + 8, y - 3);
      }
    }
    ctx.restore();
  }
}
