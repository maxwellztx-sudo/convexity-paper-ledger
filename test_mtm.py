"""Offline regressions for the production mark-price path."""
import unittest
from datetime import datetime, date
from ledger_core import Book, Position, d, book_from_state, SGT
from mtm_ledger import ms, select_price, decision, align, latest_cutoff, replay
from mtm_fetch import load_data


class MarkPriceTests(unittest.TestCase):
    def test_exact_open_prefers_five_minutes(self):
        t = ms('2026-12-09T10:00')
        bars = [dict(t=t, i='15m', o='101', c='999'), dict(t=t, i='5m', o='100', c='888'),
                dict(t=t-300000, i='5m', o='50')]
        self.assertEqual(select_price(bars, t), (d(100), '5m'))
        self.assertEqual(select_price(bars[:1], t), (d(101), '15m'))
        with self.assertRaises(ValueError):
            select_price(bars, t+1)
        with self.assertRaises(ValueError):
            select_price(bars[:1], t, delayed=True)

    def test_wait_then_retry_and_same_day_guard(self):
        day = date(2026,12,9)
        t = ms('2026-12-09T10:00')
        yesterday = dict(coin='BTC', time=t-86400000)
        eth = dict(coin='ETH', time=t-10000)
        self.assertIsNone(decision(day, [yesterday,eth], t, set())[0])
        late = dict(coin='BTC', time=t+60000)
        self.assertIsNone(decision(day, [late], t+120000, set())[0])
        self.assertEqual(decision(day, [late], t+300000, set())[0], t+300000)
        # Even exactly on a bar boundary, use the NEXT bar, never the current open.
        self.assertEqual(decision(day, [dict(coin='BTC', time=t)], t+300000, set())[0], t+300000)
        self.assertIsNone(decision(day, [late], t+600000, {str(day)})[0])
        self.assertEqual(decision(day, [dict(coin='BTC',time=t-1)], t, set())[0], t)

    def test_share_alignment_and_restored_idempotence(self):
        day = date(2026,12,9)
        book = Book(cash=d('102173.47'), positions={'BTC':Position(d('-.24345'),d('59186'))})
        row = align(book, day, d('-.04010'), d('1463687.09'), d('59186'))
        self.assertEqual(row['target'], d('-.00280'))
        self.assertEqual(row['qty'], d('.24065'))
        self.assertEqual(row['fee'], d('6.41'))
        cash = book.cash
        self.assertIsNone(align(book, day, d('-1'),d('1000000'),d('60000')))
        self.assertEqual(book.cash,cash)
        restored = book_from_state(dict(cash=str(book.cash),processed_dates=list(book.processed_dates),positions={'BTC':dict(szi=str(book.szi()),entry_px=str(book.entry()))}))
        self.assertIsNone(align(restored, day, d('-1'),d('1000000'),d('60000')))
        for target, expected in [('-.000001','-.00001'),('.000001','.00001'),('0','0')]:
            other = Book()
            self.assertEqual(align(other, day,d(target),d('10000000'),d('60000'))['target'],d(expected))

    def test_waiting_does_not_mark_processed(self):
        book = Book()
        day = date(2026,12,9)
        t=ms('2026-12-09T10:00')
        event,_=decision(day,[],t,book.processed_dates)
        self.assertIsNone(event)
        self.assertNotIn(str(day),book.processed_dates)
        late=[dict(time=t+1,coin='BTC')]
        event,_=decision(day,late,t+300000,book.processed_dates)
        self.assertEqual(event,t+300000)
        align(book,day,d('-1'),d('1000000'),d('60000'))
        self.assertIn(str(day),book.processed_dates)

    def test_delayed_replay_end_to_end(self):
        t = ms('2026-11-19T10:00')
        fill = dict(coin='BTC', time=t+60000, startPosition='-10', side='B', sz='2', px='99', fee='0.1')
        data = dict(fills=[fill], av=[(t-3600000,d('1000000'))], flows=[], vault_funding=[],
                    funding=[dict(time=t,fundingRate='0.001')],
                    hourly=[dict(t=t-3600000,o='100',c='100'),dict(t=t,o='100',c='100')],
                    candles=[dict(t=t,i='5m',o='100'),dict(t=t+300000,i='5m',o='101')])
        first = replay(data,t,t)
        self.assertEqual(first['trades'],[])
        self.assertEqual(first['book'].processed_dates,set())
        second = replay(data,t,t+300000)
        self.assertEqual(len(second['trades']),1)
        self.assertEqual(second['trades'][0]['new_price'],d('101'))
        self.assertEqual(second['end'],t+300000)
        self.assertEqual(second['hourly'][0]['position'],0)
        third = replay(data,t,t+600000)
        self.assertEqual(second['trades'],third['trades'])
        self.assertEqual(second['book'].cash,third['book'].cash)

    def test_latest_closed_ten(self):
        for time, expected in [('10:00','2026-12-08'),('10:04','2026-12-08'),('10:05','2026-12-09')]:
            now=datetime.fromisoformat('2026-12-09T'+time).replace(tzinfo=SGT)
            self.assertEqual(latest_cutoff(now), ms(expected+'T10:00'))

    def test_reference_return_and_quiet_day(self):
        result=replay(load_data(ms('2026-12-08T10:00'),offline=True),ms('2026-12-08T10:00'))
        self.assertEqual(f"{result['hourly'][-1]['ret']*100:.2f}",'12.41')
        self.assertEqual(f"{result['hourly'][-1]['btc_ret']*100:.2f}",'-25.42')
        self.assertEqual(len(result['trades']),19)
        self.assertNotIn('2026-12-02',result['book'].processed_dates)
        self.assertEqual(result['hourly'][0]['ret'],0)


if __name__ == '__main__':
    unittest.main()
