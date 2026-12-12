"""Triagem GEZEN / ICT. Executar da raiz do MT5-Dash com Python 3.11+.

Somente leitura; não importa o projeto, não inicia serviços, não altera ideias.
Exemplo: py -3.14 <este-arquivo> --db data/ops.sqlite --cutoff 2026-12-12
Cutoff exclusivo no relógio do servidor. Custo fixo simulado: 0,05R por operação.
O sinal vale só para a última H4 já fechada; não simula alerta Pine ou fills de corretora.
"""
import argparse
import json
import math
import random
import sqlite3
import statistics
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path


def price(value):
    """Unidade de 1e-9; aceita somente o ruído de representação de um float."""
    raw = Decimal(str(value))
    i = round(raw * 10**9)
    if abs(raw - Decimal(i)/10**9) > Decimal.from_float(math.ulp(float(raw))):
        raise ValueError(f'Preço não representável na escala da triagem: {value}')
    return i


def pattern(bars, side, tick):
    # Espelho transforma o caso vendido nas mesmas regras do comprado. Parâmetros
    # padrão da versão enviada: todas as famílias, sem exigir gap para as estrelas.
    a, b, c = [(o,h,l,k) if side == 'long' else (-o,-l,-h,-k) for o,h,l,k in bars]
    ao,ah,al,ac = a; bo,bh,bl,bc = b; co,ch,cl,cc = c
    ra,rb,rc = [max(h-l,tick,1) for o,h,l,k in (a,b,c)]
    ba,bb,bt = [abs(k-o) for o,h,l,k in (a,b,c)]
    first_bear = ac < ao
    strong_bear = first_bear and 100*ba >= 55*ra
    doji = 10*bb <= rb
    star = strong_bear and 5*bb <= 2*ba and 2*max(bo,bc) <= ao+ac
    star_confirm = cc > co and 2*cc >= max(ao+ac, 2*co+ba)
    intact = cl >= min(al,bl)
    # A primeira montagem elegível tem precedência mesmo que a terceira vela a invalide.
    if strong_bear and doji and bh < al and co > bh:
        return 'baby' if star_confirm and cl > bh else None
    if first_bear and bc > bo and bo <= ac and bc >= ao and bb > ba:
        return 'outside' if cc > co and cc > bc and intact else None
    if strong_bear and bc > bo and bo >= ac and bc <= ao and bb < ba:
        return 'inside' if cc > co and cc > ao and intact else None
    if star:
        return ('doji_star' if doji else 'star') if star_confirm and intact else None
    def strong_up(o,h,k,r,body):
        return k > o and 100*body >= 55*r and 4*(h-k) <= r
    if (strong_up(ao,ah,ac,ra,ba) and strong_up(bo,bh,bc,rb,bb)
            and ao-tick <= bo <= ac+tick and bc > ac and bo-tick <= co <= bc+tick):
        return 'soldiers' if strong_up(co,ch,cc,rc,bt) and cc > bc and cl >= bl else None
    return None


def observe(db, cutoff):
    times = defaultdict(list); data = defaultdict(list)
    raw = Counter(); excluded = Counter(); samples = defaultdict(list)
    span = timedelta(hours=4)
    iso = cutoff.isoformat(timespec='seconds')
    for sym,t,txt in db.execute("SELECT symbol,timestamp,payload FROM ict_bars WHERE timeframe='H4' AND timestamp<? ORDER BY symbol,timestamp", (iso,)):
        b = json.loads(txt)
        bar = tuple(price(b[k]) for k in ('open','high','low','close'))
        o,h,l,k = bar
        if b['time'] != t or not (l <= min(o,k) <= max(o,k) <= h):
            raise ValueError(f'OHLC/tempo inválido: {sym} {t}')
        if not data[sym]:
            anchor = o; grid = 0
        # Maior passo compatível com os preços já observados; não usa preços futuros
        # nem presume que os dígitos decimais sejam o tick negociável do instrumento.
        grid = math.gcd(grid, *(abs(v-anchor) for v in bar))
        times[sym].append(datetime.fromisoformat(t) + span); data[sym].append((bar,grid))
    sql = """SELECT source,symbol,canonical_symbol,direction,detected_at,payload FROM ict_ideas
             WHERE source IN ('live','replay') AND timeframe IN ('H1','M15') AND detected_at<?
             ORDER BY detected_at,idea_id"""
    for source,sym,canon,side,t,txt in db.execute(sql, (iso,)):
        raw[source] += 1; detected = datetime.fromisoformat(t); st = times[sym]
        j = bisect_right(st,detected) - 1
        if (j < 2 or detected-st[j] >= span or st[j]-st[j-1] != span or st[j-1]-st[j-2] != span):
            excluded[source,'sem H4 recente/contígua'] += 1; continue
        if side not in ('long','short'):
            raise ValueError(f'Direção inválida: {side}')
        bars = [row[0] for row in data[sym][j-2:j+1]]
        label = pattern(bars,side,0)
        if label != pattern(bars,side,data[sym][j][1]):
            excluded[source,'depende do tick exato'] += 1; continue
        color = bars[-1][3] > bars[-1][0] if side == 'long' else bars[-1][3] < bars[-1][0]
        assert not label or color
        obj = json.loads(txt); arms = {}
        for name,ok,rk,stamp in [('limit','limit_outcome','limit_r',(obj.get('limit_trade') or {}).get('at')),
                                 ('m5','outcome','result_r',obj.get('resolved_at'))]:
            if (obj.get(ok) in ('alvo','stop','tempo') and obj.get(rk) is not None and stamp
                    and detected <= datetime.fromisoformat(stamp) < cutoff):
                arms[name] = (obj[ok], float(obj[rk])-0.05)
        samples[source].append((detected.date(), color, label, arms, canon or sym))
    return raw, excluded, samples


def day_interval(rows):
    # Mesmo sorteio de dias para os dois filtros aninhados; unidade = data de detecção.
    by_day = defaultdict(list)
    for day,color,label,arms,_ in rows:
        if 'limit' in arms:
            by_day[day].append((color,label,arms['limit'][1]))
    if sum(any(label for _,label,_ in trades) for trades in by_day.values()) < 2:
        return None
    dates = sorted(by_day); rng = random.Random(20261212); diffs = []
    for _ in range(3000):
        draw = [row for d in rng.choices(dates, k=len(dates)) for row in by_day[d]]
        full = [v for _,label,v in draw if label]; simple = [v for color,_,v in draw if color]
        if full and simple:
            diffs.append(sum(full)/len(full)-sum(simple)/len(simple))
    q = statistics.quantiles(diffs, n=1000, method='inclusive')
    return round(q[24],3), round(q[974],3)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db', type=Path, default=Path('data/ops.sqlite'))
    p.add_argument('--cutoff', default='2026-12-12')
    args = p.parse_args()
    with sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro', uri=True, timeout=3) as db:
        db.execute('PRAGMA query_only=ON'); db.execute('BEGIN')
        raw, excluded, samples = observe(db, datetime.fromisoformat(args.cutoff))
        db.rollback()
    for source in ('live','replay'):
        rows = samples[source]
        print(source, 'originais:', raw[source], 'exclusões:', {k:n for (s,k),n in excluded.items() if s==source})
        for group,test in [('ICT',lambda r: True),('cor H4',lambda r: r[1]),('GEZEN H4',lambda r: r[2])]:
            chosen = [r for r in rows if test(r)]
            print(' ', group, 'ideias:',len(chosen))
            for arm in ('limit','m5'):
                results = [r[3][arm] for r in chosen if arm in r[3]]
                mean = statistics.mean(v for _,v in results) if results else None
                print('   ',arm,'n:',len(results),'E[R] líquido:',round(mean,4) if mean is not None else None,'desfechos:',dict(Counter(k for k,_ in results)))
        print('  famílias:',dict(Counter(label for _,_,label,_,_ in rows if label)))
        print('  IC95 descritivo (delta GEZEN menos cor, limit, por dia):',day_interval(rows))
