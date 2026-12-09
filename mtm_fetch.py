"""Bounded, persisted public requests. No wallet or exchange/order endpoints."""
import hashlib
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'mtm_data'
USER = '0x5661a070eb13c7c55ac3210b2447d4bea426cbf5'
MAX_DOWNLOAD = 300 * 1024 * 1024
_downloaded = 0


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('API redirects are not allowed')


def fetch(payload):
    global _downloaded
    encoded = json.dumps(payload, sort_keys=True).encode()
    name = hashlib.sha256(encoded).hexdigest()[:20]
    folder = DATA / 'updates'
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / (name + '_response.json')
    if dest.exists():
        return json.loads(dest.read_text())
    (folder / (name + '_request.json')).write_bytes(encoded)
    request = urllib.request.Request('https://api.hyperliquid.xyz/info', data=encoded,
                                    headers={'Content-Type': 'application/json'})
    tmp = dest.with_suffix('.tmp')
    size = 0
    with urllib.request.build_opener(NoRedirect).open(request, timeout=40) as response, tmp.open('wb') as out:
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            size += len(chunk)
            _downloaded += len(chunk)
            if size > 4 * 1024 * 1024 or _downloaded > MAX_DOWNLOAD:
                raise ValueError('download budget exceeded')
            out.write(chunk)
    data = json.loads(tmp.read_text())
    tmp.replace(dest)
    (folder / (name + '_status.json')).write_text(json.dumps({'http_status': 200, 'bytes': size}))
    print(f"cached {payload['type']}: {size} bytes", flush=True)
    return data


def timed(kind, start, end, **extra):
    """One-day chunks; paginate limits without discarding same-millisecond events."""
    result = []
    while start <= end:
        stop = min(end, start + 86400000 - 1)
        payload = dict(type=kind, startTime=start, endTime=stop, **extra)
        page = fetch(payload)
        if not isinstance(page, list):
            raise ValueError(f'invalid {kind} response')
        if len(page) >= 500:  # conservative below every relevant endpoint's cap
            if stop == start:
                raise ValueError('too many events in one millisecond; cannot prove completeness')
            mid = (start + stop) // 2
            result.extend(timed(kind, start, mid, **extra))
            result.extend(timed(kind, mid + 1, stop, **extra))
        else:
            result.extend(page)
        start = stop + 1
    return result


def read(name):
    return json.loads((DATA / (name + '_response.json')).read_text())


def unique(rows):
    return list({json.dumps(r, sort_keys=True): r for r in rows}.values())


def load_data(end, offline=False):
    from mtm_ledger import ms
    names = ('fills', 'flows', 'funding', 'vault_funding')
    data = {n: unique(read(n + '_early') + read(n)) for n in names}
    data['hourly'] = read('candles_1h_early') + read('candles_1h')
    data['candles'] = read('candles_15m_early') + read('candles_5m')
    from ledger_core import av_series_from_portfolio
    data['av'] = av_series_from_portfolio(read('details')['portfolio'])
    if offline:
        return data
    start = ms('2026-12-08T10:00')
    if end < start:
        return data
    for n, kind, extra in (
        ('fills', 'userFillsByTime', dict(user=USER, aggregateByTime=False)),
        ('flows', 'userNonFundingLedgerUpdates', dict(user=USER)),
        ('funding', 'fundingHistory', dict(coin='BTC')),
        ('vault_funding', 'userFunding', dict(user=USER)),
    ):
        data[n] = unique(data[n] + timed(kind, start, end, **extra))
    for interval in ('1h', '5m', '15m'):
        cursor = start
        while cursor <= end:
            stop = min(end, cursor + 86400000 - 1)
            rows = fetch(dict(type='candleSnapshot', req=dict(coin='BTC', interval=interval, startTime=cursor, endTime=stop)))
            if not isinstance(rows, list):
                raise ValueError('invalid candle response')
            data['hourly' if interval == '1h' else 'candles'].extend(rows)
            cursor = stop + 1
    # Preserve already used historical anchors, even as rolling portfolio changes.
    av_path = DATA / 'equity_anchors.json'
    av = dict(data['av'])
    if av_path.exists():
        av.update({int(t): __import__('decimal').Decimal(v) for t, v in json.loads(av_path.read_text())})
    # vaultDetails has no time parameter; persist one snapshot per update cutoff.
    details_path = DATA / f'details-{end}.json'
    if details_path.exists():
        details = json.loads(details_path.read_text())
    else:
        # Do not reuse the hash cache for this changing endpoint.
        request = dict(type='vaultDetails', vaultAddress=USER)
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:20]
        (DATA / 'updates' / (digest + '_response.json')).unlink(missing_ok=True)
        details = fetch(request)
        details_path.write_text(json.dumps(details))
    newest = max(av)
    for t, value in av_series_from_portfolio(details['portfolio']):
        if t > newest:
            av[t] = value
    av_path.write_text(json.dumps(sorted(av.items()), default=str))
    data['av'] = sorted(av.items())
    return data
