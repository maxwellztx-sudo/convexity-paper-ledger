"""Independent interval P&L reconciliation of persisted production outputs."""
import json
from decimal import Decimal as D, getcontext
from datetime import datetime
from pathlib import Path
getcontext().prec = 40
ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'mtm_data'


def verify():
    load = lambda p: json.loads(p.read_text())
    rows = load(DATA/'mtm_hourly.json')
    trades = load(DATA/'mtm_trades.json')
    funding = load(DATA/'funding_early_response.json') + load(DATA/'funding_response.json')
    candles = load(DATA/'candles_1h_early_response.json') + load(DATA/'candles_1h_response.json')
    for path in sorted((DATA/'updates').glob('*_request.json')):
        request = load(path)
        response = path.with_name(path.name.replace('_request','_response'))
        if not response.exists():
            continue
        if request['type'] == 'fundingHistory':
            funding += load(response)
        if request['type'] == 'candleSnapshot' and request['req']['interval'] == '1h':
            candles += load(response)
    funding = {int(f['time']):f for f in funding}
    prices = {int(c['t']):D(c['o']) for c in candles}
    ts = lambda s:int(datetime.fromisoformat(s).timestamp()*1000)
    assert D(rows[0]['ret']) == D(rows[0]['btc_ret']) == 0
    assert len({t['date'] for t in trades}) == len(trades)
    for a,b in zip(rows,rows[1:]):
        t0,t1=ts(a['time_sgt']),ts(b['time_sgt'])
        pos=D(a['position'])
        change=pos*(D(b['price'])-D(a['price']))
        events=[(t,0,f) for t,f in funding.items() if t0<t<=t1]
        events += [(ts(t['time_sgt']),1,t) for t in trades if t0<ts(t['time_sgt'])<=t1]
        for time,kind,event in sorted(events):
            if kind == 0:
                change -= pos*prices[time//3600000*3600000]*D(event['fundingRate'])
            else:
                qty=D(event['qty'])
                change += qty*(D(b['price'])-D(event['new_price']))-D(event['fee'])
                pos += qty
        assert abs(D(b['equity'])-D(a['equity'])-change)<D('1e-25'), b
        assert pos==D(b['position'])
    reference = next(r for r in rows if r['time_sgt'].startswith('2026-12-08T10:00'))
    assert f"{D(reference['ret'])*100:.2f}"=='12.41'
    assert f"{D(reference['btc_ret'])*100:.2f}"=='-25.42'
    result=dict(status='PASS',hourly_intervals=len(rows)-1,trades=len(trades),
                zero_origin=True,unique_trade_dates=True,reference_1208=True)
    (DATA/'reconciliation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(result)


if __name__ == '__main__':
    verify()
