"""Deterministic 10:00 SGT share-aligned ledger, using exact candle opens."""
from datetime import datetime, timedelta
from decimal import getcontext
from ledger_core import (Book, SGT, d, signed_fill, share_target, q_money,
                         TAKER_FEE_RATE, check_direction, px_at, flows_between,
                         funding_payments_vault)
from report_charts import action_cn
getcontext().prec = 40
HOUR = 3600000
FIVE = 300000
DAY = 86400000


def ms(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=SGT).timestamp() * 1000)


def dt(t):
    return datetime.fromtimestamp(t / 1000, SGT)


START = ms('2026-11-19T10:00')


def latest_cutoff(now):
    candidate = now.replace(hour=10, minute=0, second=0, microsecond=0)
    # A 10:00 five-minute bar must have closed before the daily publication.
    if now < candidate + timedelta(minutes=5):
        candidate -= timedelta(days=1)
    return int(candidate.timestamp() * 1000)


def select_price(candles, t, delayed=False):
    for interval in (('5m',) if delayed else ('5m', '15m')):
        matches = [c for c in candles if int(c['t']) == t and c['i'] == interval]
        if matches:
            price = d(matches[0]['o'])
            if not price.is_finite() or price <= 0 or any(d(c['o']) != price for c in matches):
                raise ValueError('invalid or inconsistent opening price')
            return price, interval
    raise ValueError(f'missing exact opening price: {dt(t)}')


def decision(day, fills, available, processed):
    key = str(day)
    cutoff = ms(key + 'T10:00')
    if key in processed:
        return None, '当日已处理，不重复调仓'
    if available < cutoff:
        return None, '等待 10:00'
    today = [int(f['time']) for f in fills if f.get('coin') == 'BTC'
             and dt(int(f['time'])).date() == day and int(f['time']) <= available]
    if not today:
        return None, '当天尚无 BTC 成交，等待成交后下一根 5m 开盘'
    first = min(today)
    execution = cutoff if first < cutoff else (first // FIVE + 1) * FIVE
    if execution > available:
        return None, '等待成交后下一根 5m 开盘'
    return execution, '10:00 调仓' if execution == cutoff else '延后至成交后下一根 5m 开盘'


def align(book, day, vault_pos, vault_equity, price):
    """Idempotent state transition; waiting days never enter processed_dates."""
    if str(day) in book.processed_dates:
        return None
    pre = book.equity({'BTC': price})
    target = share_target(vault_pos, pre, vault_equity)
    before = book.szi()
    qty = target - before
    fee = q_money(abs(qty) * price * TAKER_FEE_RATE)
    book.apply_trade('BTC', qty, price, fee)
    check_direction(book.szi(), vault_pos)
    book.processed_dates.add(str(day))
    return dict(date=str(day), vault_position=vault_pos, vault_equity=vault_equity,
                equity_pre=pre, target=target, qty=qty, fee=fee, new_price=price,
                action=action_cn(before, qty))


def replay(data, cutoff, available=None):
    available = cutoff if available is None else available
    fills = sorted((f for f in data['fills'] if f['coin'] == 'BTC'), key=lambda f: int(f['time']))
    pos = d(fills[0]['startPosition'])
    for f in fills:
        if d(f['startPosition']) != pos:
            raise ValueError(f"broken vault position chain at {f['time']}")
        pos += signed_fill(f)
    hourly = {int(c['t']): c for c in data['hourly']}
    hc = sorted(hourly.values(), key=lambda c: int(c['t']))
    def mark(t):
        if t not in hourly:
            raise ValueError(f'missing exact hourly open {dt(t)}')
        return d(hourly[t]['o'])
    def pos_at(t):
        return d(fills[0]['startPosition']) + sum((signed_fill(f) for f in fills if int(f['time']) < t), d(0))
    def equity_at(t, price):
        anchor, value = [a for a in data['av'] if a[0] < t][-1]
        if anchor // HOUR * HOUR not in hourly:
            raise ValueError('missing equity anchor candle')
        p = pos_at(anchor)
        eq = value + p * (price - px_at(hc, anchor))
        eq += flows_between(data['flows'], anchor, t) + funding_payments_vault(data['vault_funding'], anchor, t)
        correction = sum((signed_fill(f) * (price - d(f['px'])) - d(f['fee'])
                          for f in fills if anchor < int(f['time']) < t), d(0))
        return eq + correction, dict(anchor_ms=anchor, anchor_equity=value, anchor_position=p, fill_correction=correction)
    events, reasons = {}, {}
    for t in range(START, cutoff + 1, DAY):
        day = dt(t).date()
        limit = available if t == cutoff else t + DAY - 1
        execution, reason = decision(day, fills, limit, set())
        reasons[str(day)] = reason
        if execution is not None:
            events[execution] = day
    end = max([cutoff] + list(events))
    funding = {int(f['time']): f for f in data['funding']}
    required = set(range(START, end + 1, HOUR))
    if not required <= {t // HOUR * HOUR for t in funding}:
        raise ValueError('missing hourly funding')
    timeline = required | set(events) | {end}
    timeline |= {t for t in funding if START <= t <= end}
    book = Book()
    rows, trades = [], []
    zero = None
    for t in sorted(timeline):
        if t in funding:
            book.cash -= book.szi() * mark(t // HOUR * HOUR) * d(funding[t]['fundingRate'])
        if t in events:
            price, interval = select_price(data['candles'], t, delayed=dt(t).hour != 10 or dt(t).minute != 0)
            if t % HOUR == 0 and price != mark(t):
                raise ValueError('hourly and execution opens disagree')
            eq, details = equity_at(t, price)
            trade = align(book, events[t], pos_at(t), eq, price)
            trades.append(dict(**trade, time_sgt=dt(t).isoformat(), price_interval=interval, **details))
        if t in required or t == end:
            price = mark(t) if t % HOUR == 0 else select_price(data['candles'], t, True)[0]
            eq = book.equity({'BTC': price})
            if zero is None:
                zero = eq
            rows.append(dict(time_sgt=dt(t).isoformat(), equity=eq, normalized_equity=d(100000)*eq/zero,
                             ret=eq/zero-1, btc_ret=price/mark(START)-1, price=price,
                             position=book.szi(), vault_position=pos_at(t)))
    book.last_funding_ms = end
    return dict(book=book, hourly=rows, trades=trades, reasons=reasons, end=end, origin_equity=zero)
