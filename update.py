#!/usr/bin/env python3
"""Update the public BTC ledger. Never commits, pushes, or places orders."""
import argparse
import csv
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from ledger_core import SGT, d, write_csv
from mtm_fetch import load_data, USER
from mtm_ledger import START, DAY, FIVE, dt, ms, latest_cutoff, replay
from report_charts import plot_paper_vs_btc, render_table, signed_pct, capital_amount
ROOT = Path(__file__).resolve().parent


def jsonout(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + '\n')
    tmp.replace(path)


def daily_table(result, end):
    bytime = {ms(r['time_sgt']): r for r in result['hourly']}
    tx = {t['date']: t for t in result['trades'] if ms(t['time_sgt']) <= end}
    table, daily = [], []
    previous = d(1)
    previous_equity = result['origin_equity']
    day = dt(START).date()
    while day <= dt(end).date():
        close = min(ms(str(day + timedelta(days=1)) + 'T00:00'), end)
        row = bytime[close]
        trade = tx.get(str(day))
        level = 1 + row['ret']
        change = level / previous - 1
        text = f"{trade['action']} {abs(trade['qty']):.5f} @ {trade['new_price']:,.0f}" if trade else '无调仓'
        # Completed days show execution equity after fees; the current day uses
        # the latest book mark. Keep the existing daily return/close convention.
        capital = trade['equity_pre'] - trade['fee'] if trade else row['equity']
        if day == dt(end).date():
            capital = row['equity']
        table.append({'日期': str(day), '当日调仓（方向、数量 BTC、成交价）': text,
                      '收盘仓位（BTC）': f"{row['position']:.5f}", '总资金': capital_amount(capital),
                      '当日收益 %': signed_pct(change),
                      '策略累计 %': signed_pct(row['ret']), 'BTC 累计 %': signed_pct(row['btc_ret'])})
        daily.append(dict(date_sgt=str(day), asof_sgt=dt(close).isoformat(), equity=row['equity'],
                          position=f"BTC:{row['position']}", vault_position=f"BTC:{row['vault_position']}",
                          daily_pnl=row['equity']-previous_equity, daily_return=change,
                          cum_return=row['ret'], btc_return=row['btc_ret'], btc_mark=row['price'],
                          status=result['reasons'][str(day)]))
        previous = level
        previous_equity = row['equity']
        day += timedelta(days=1)
    return table, daily


def post_text(row, tx, reason):
    action = f"{tx['action']} {abs(tx['qty']):.5f} BTC" if tx else '未调仓，数量 0.00000 BTC'
    text = (f"今天{action}。当日收益{signed_pct(row['daily_return'])}，自11月19日10:00起，"
            f"策略累计{signed_pct(row['cum_return'])}，同期BTC累计{signed_pct(row['btc_return'])}。"
            '按每日10:00新加坡时间记录，仓位随金库份额调整；当日数据截至图示时点，持续观察收益变化。非投资建议。')
    if not tx:
        text = text.replace('持续观察收益变化', '等待当天成交后再调仓')
    assert 80 <= len(text) <= 150, len(text)
    assert not any(s in text.lower() for s in ('convexity', '模拟', '回溯', '虚拟', 'http', '美元', 'USD'))
    return text + '\n'


def persist(result, cutoff):
    initial_capital = d(json.loads((ROOT / 'state.json').read_text())['initial_capital'])
    reports, charts = ROOT / 'reports', ROOT / 'charts'
    reports.mkdir(exist_ok=True)
    charts.mkdir(exist_ok=True)
    end = result['end']
    table, daily = daily_table(result, end)
    write_csv(ROOT / 'daily.csv', list(daily[0]), daily)
    trade_fields = ['date', 'time_sgt', 'vault_position', 'vault_equity', 'equity_pre', 'target',
                    'qty', 'fee', 'new_price', 'action', 'price_interval', 'anchor_ms',
                    'anchor_equity', 'anchor_position', 'fill_correction']
    write_csv(ROOT / 'trades.csv', trade_fields, result['trades'])
    write_csv(ROOT / 'replay_audit.csv', trade_fields, result['trades'])
    write_csv(reports / 'equity_history.csv', list(daily[0]), daily)
    write_csv(reports / 'rebalance_table.csv', list(table[0]), table)
    jsonout(ROOT / 'mtm_data' / 'mtm_hourly.json', result['hourly'])
    jsonout(ROOT / 'mtm_data' / 'mtm_trades.json', result['trades'])
    tx = {t['date']: t for t in result['trades']}
    for t in range(START, cutoff + 1, DAY):
        stop = end if t == cutoff else t
        day = str(dt(t).date())
        curve = [dict(dt=dt(ms(r['time_sgt'])), ret=r['ret'], btc_ret=r['btc_ret'])
                 for r in result['hourly'] if ms(r['time_sgt']) <= stop]
        points = [(dt(ms(r['time_sgt'])), r['target']) for r in result['trades'] if ms(r['time_sgt']) <= stop]
        if not points:
            points = [(dt(START), d(0))]
        points.append((dt(stop), next(r['position'] for r in reversed(result['hourly']) if ms(r['time_sgt']) <= stop)))
        plot_paper_vs_btc(curve, [], [charts / f'{day}.png'], dict(dt=dt(START), position_points=points))
        one_table, one_daily = daily_table(result, stop)
        render_result_table(result, stop, charts / f'table-{day}.png', initial_capital, one_table)
        visible_tx = tx.get(day)
        if visible_tx and ms(visible_tx['time_sgt']) > stop:
            visible_tx = None
        post = post_text(one_daily[-1], visible_tx, result['reasons'][day])
        (reports / f'{day}.md').write_text(f"# {day} 调仓记录\n\n{post}\n状态：{result['reasons'][day]}。\n\n"
                                          f"![策略 vs BTC](../charts/{day}.png)\n\n![调仓记录](../charts/table-{day}.png)\n")
    latest = str(dt(cutoff).date())
    shutil.copyfile(charts / f'{latest}.png', charts / 'pnl_vs_btc.png')
    shutil.copyfile(reports / f'{latest}.md', reports / 'latest.md')
    (reports / 'latest_post.txt').write_text(post_text(daily[-1], tx.get(latest), result['reasons'][latest]))
    cutoff_row = next(r for r in result['hourly'] if ms(r['time_sgt']) == cutoff)
    jsonout(reports / 'latest_10am.json', cutoff_row)
    book = result['book']
    state = dict(ledger_version='mtm_10_sgt_v1', start_date='2026-11-19', last_date=latest,
                 asof_sgt=dt(end).isoformat(), daily_cutoff_sgt=dt(cutoff).isoformat(),
                 initial_capital='100000', origin_equity=result['origin_equity'], cash=book.cash,
                 positions={c: dict(szi=p.szi, entry_px=p.entry_px) for c,p in book.positions.items()},
                 last_funding_ms=book.last_funding_ms, processed_dates=sorted(book.processed_dates),
                 pending_dates={day: reason for day,reason in result['reasons'].items() if day not in book.processed_dates},
                 vault=USER)
    jsonout(ROOT / 'state.json', state)


def render_result_table(result, end, dest, initial_capital, rows=None):
    if rows is None:
        rows, _ = daily_table(result, end)
    latest = next(r for r in result['hourly'] if ms(r['time_sgt']) == end)
    today_trades = [t for t in result['trades']
                    if t['date'] == str(dt(end).date()) and ms(t['time_sgt']) <= end]
    rebalance = max((ms(t['time_sgt']) for t in today_trades), default=None)
    render_table(rows, dest, dt(end), initial_capital=initial_capital,
                 current_capital=latest['equity'],
                 rebalance_at=dt(rebalance) if rebalance is not None else None)


def render_cached_table(day):
    """Render one table from persisted marks, without fetching or writing ledger data."""
    state = json.loads((ROOT / 'state.json').read_text())
    hourly = json.loads((ROOT / 'mtm_data' / 'mtm_hourly.json').read_text())
    trades = json.loads((ROOT / 'mtm_data' / 'mtm_trades.json').read_text())
    for row in hourly:
        for key in ('equity', 'ret', 'btc_ret', 'position', 'vault_position', 'price'):
            row[key] = d(row[key])
    for trade in trades:
        for key in ('qty', 'new_price', 'equity_pre', 'fee'):
            trade[key] = d(trade[key])
    times = [ms(r['time_sgt']) for r in hourly if str(dt(ms(r['time_sgt'])).date()) == day]
    if not times:
        raise ValueError(f'no cached marks for {day}')
    result = dict(hourly=hourly, trades=trades, origin_equity=d(state['origin_equity']),
                  reasons={str(dt(ms(r['time_sgt'])).date()): '' for r in hourly})
    dest = ROOT / 'charts' / f'table-{day}.png'
    render_result_table(result, max(times), dest, d(state['initial_capital']))
    print(f'table={dest}; asof={dt(max(times))}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-git', action='store_true', help='compatibility flag; git is always disabled')
    parser.add_argument('--offline', action='store_true', help='use the frozen reference inputs (through 12-08)')
    parser.add_argument('--through', help='SGT date to rebuild through 10:00')
    parser.add_argument('--table-only', action='store_true',
                        help='with --offline --through DATE, render only the cached table at its last mark')
    args = parser.parse_args()
    if args.table_only:
        if not args.offline or not args.through:
            parser.error('--table-only requires --offline --through DATE')
        render_cached_table(args.through)
        return
    now = datetime.now(SGT)
    cutoff = ms(args.through + 'T10:00') if args.through else latest_cutoff(now)
    if cutoff > latest_cutoff(now):
        raise ValueError('requested 10:00 candle has not closed')
    available = cutoff if args.through else max(cutoff, int(now.timestamp()*1000)//FIVE*FIVE-FIVE)
    data = load_data(available + FIVE, args.offline)
    result = replay(data, cutoff, available)
    path = ROOT / 'trades.csv'
    old = list(csv.DictReader(path.open())) if path.exists() else []
    prior_keys = {(r.get('date'), r.get('time_sgt')) for r in old}
    new_count = sum((r['date'],r['time_sgt']) not in prior_keys for r in result['trades'])
    persist(result, cutoff)
    last = result['hourly'][-1]
    print(f"asof={dt(result['end'])}; new ledger trades={new_count}; strategy={signed_pct(last['ret'])}; BTC={signed_pct(last['btc_ret'])}")


if __name__ == '__main__':
    main()
