"""Synthetic, offline regressions for share alignment."""
import csv
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

import ledger_core as core
from check_direction import check_file


def fixture(day=date(2026, 11, 29), before='-3.47', after='-0.04010', equity='1463687.09', px='59186'):
    ts = int(datetime(day.year, day.month, day.day, 9, 45, tzinfo=core.SGT).timestamp() * 1000)
    qty = D(after) - D(before)
    fills = [dict(time=ts, startPosition=before, side='B' if qty >= 0 else 'A', sz=str(abs(qty)), px=px)]
    portfolio = [['day', {'accountValueHistory': [[ts - 3600000, equity]]}]]
    candles = [dict(t=ts-3600000, o=px, c=px), dict(t=ts, o=px, c=px)]
    return ts, fills, portfolio, candles


class ShareAlignment(unittest.TestCase):
    def live(self, book=None, before='-3.47', after='-0.04010', equity='1463687.09', flows=None, funding=None, mark='59186'):
        ts, fills, portfolio, candles = fixture(before=before, after=after, equity=equity)
        book = book or core.Book(cash=D('102173.47'), positions={'BTC': core.Position(D('-0.24345'), D('59186'))}, last_funding_ms=ts-3600000)
        result = core.apply_live_day(book, date(2026,11,29), fills, flows or [], funding or [], candles, portfolio, D(mark), ts+60000, book.cash)
        return result

    def test_large_short_reduction_does_not_cross_zero(self):
        result = self.live()
        self.assertEqual(result['book'].szi(), D('-0.00280'))
        self.assertEqual(result['audit']['qty'], '0.24065')
        self.assertEqual(D(result['audit']['virtual_equity']), D('102173.47'))
        self.assertEqual(D(result['audit']['fee']), core.q_money(D('0.24065')*D('59186')*core.TAKER_FEE_RATE))

    def test_deposit_uses_new_equity_and_new_position(self):
        ts, *_ = fixture()
        book = core.Book(positions={'BTC': core.Position(D('-1'), D('59186'))})
        result = self.live(book, before='-10', after='-20', equity='1000000', flows=[dict(time=ts-1, delta=dict(type='vaultDeposit', usdc='1000000'))])
        self.assertEqual(result['book'].szi(), D('-1'))
        self.assertEqual(result['trades'], [])
        self.assertEqual(D(result['audit']['vault_equity']), D('2000000'))

    def test_afternoon_mark_cannot_change_target(self):
        self.assertEqual(self.live(mark='70000')['audit'], self.live(mark='50000')['audit'])

    def test_funding_precedes_target(self):
        ts, *_ = fixture()
        event = dict(time=ts, fundingRate='0.001', coin='BTC')
        result = self.live(funding=[event])
        expected = D('102173.47') + D('0.24345')*D('59186')*D('0.001')
        self.assertEqual(D(result['audit']['virtual_equity']), expected)
        self.assertEqual(result['book'].szi(), core.q_size(D('-0.04010')*expected/D('1463687.09')))

    def test_zero_small_and_true_direction_change(self):
        for after, target in [('0','0'), ('-0.000001','-0.00001'), ('0.000001','0.00001'), ('1','0.06981')]:
            with self.subTest(after=after):
                self.assertEqual(self.live(after=after)['book'].szi(), D(target))
        with self.assertRaises(ValueError):
            core.share_target(D('-1'), D('100'), D('0'))
        with self.assertRaises(ValueError):
            core.check_direction(D('0.00001'), D('-1'))

    def test_repeat_and_state_reload_do_not_trade(self):
        first = self.live()
        book = first['book']
        cash = book.cash
        self.assertEqual(self.live(book)['trades'], [])
        self.assertEqual(book.cash, cash)
        restored = core.book_from_state(dict(cash=str(book.cash), last_funding_ms=book.last_funding_ms, processed_dates=list(book.processed_dates), positions={'BTC': dict(szi=str(book.szi()),entry_px=str(book.entry()))}))
        self.assertEqual(self.live(restored)['trades'], [])

    def test_replay_two_steps_quiet_day_and_checker(self):
        ts, fills, portfolio, candles = fixture(core.START_DATE, '-5.73308', '-4', '1000000', '62752')
        end = ts + 86400000
        funding = [dict(time=end, fundingRate='0.001', coin='BTC')]
        result = core.run_ledger(fills, [], funding, candles, portfolio, D('62752'), end, through=date(2026,11,20))
        self.assertEqual([t['source'] for t in result['trades']], ['replay_init','replay_strategy'])
        self.assertEqual(D(result['origin']['virtual_szi']), D('-0.57331'))
        eq_pre = D('100000') - core.q_money(D('0.57331')*D('62752')*core.TAKER_FEE_RATE)
        self.assertEqual(D(result['audit'][0]['target_szi']), core.q_size(D('-4')*eq_pre/D('1000000')))
        self.assertEqual(len(result['daily']), 2)
        self.assertTrue(all(r['note']==core.NOTE_REPLAY for r in result['daily']))
        self.assertGreater(D(result['daily'][1]['virtual_equity']), D(result['daily'][0]['virtual_equity']))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'daily.csv'
            core.write_csv(path, list(result['daily'][0]), result['daily'])
            self.assertEqual(check_file(path), 2)
            result['daily'][1]['position'] = 'BTC:0.00159'
            core.write_csv(path, list(result['daily'][0]), result['daily'])
            with self.assertRaises(ValueError):
                check_file(path)


if __name__ == '__main__':
    unittest.main()
