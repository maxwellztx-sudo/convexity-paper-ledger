"""Offline presentation regressions against the persisted book and trade cache."""
import csv
import json
import unittest
from datetime import date, timedelta
from decimal import Decimal as D
from unittest.mock import patch

from ledger_core import book_from_state
from mtm_ledger import dt, ms
from report_charts import TABLE_MAX_ROWS, capital_amount, capital_caption, render_table
import update


class TableCapitalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = json.loads((update.ROOT / 'state.json').read_text())
        cls.hourly = json.loads((update.ROOT / 'mtm_data/mtm_hourly.json').read_text())
        cls.trades = json.loads((update.ROOT / 'mtm_data/mtm_trades.json').read_text())

    def cached_table(self):
        with patch('update.render_table') as render, \
             patch('update.load_data', side_effect=AssertionError('must use persisted marks')), \
             patch('socket.socket.connect', side_effect=AssertionError('network forbidden')), \
             patch('sys.argv', ['update.py', '--offline', '--table-only', '--through', '2026-12-09']):
            update.main()
        render.assert_called_once()
        return render.call_args

    def test_latest_capital_matches_book_and_cumulative_return(self):
        args, kwargs = self.cached_table()
        latest = self.hourly[-1]
        actual = book_from_state(self.state).equity({'BTC': D(latest['price'])})
        self.assertEqual(kwargs['current_capital'], actual)
        self.assertEqual(kwargs['initial_capital'], D(self.state['initial_capital']))
        self.assertEqual(actual, D(latest['equity']))
        self.assertNotEqual(actual, D(latest['normalized_equity']))
        self.assertEqual(args[0][-1]['总资金'], '112,169')
        shown = D(args[0][-1]['总资金'].replace(',', ''))
        pct = D(args[0][-1]['策略累计 %'].rstrip('%'))
        origin = D(self.state['origin_equity'])
        # Allow only whole-USDC and two-decimal percentage display rounding.
        self.assertLessEqual(abs((shown / origin - 1) * 100 - pct),
                             D('.005') + D('.5') / origin * 100)
        self.assertEqual(args[0][-1]['策略累计 %'], '+12.19%')
        self.assertEqual(capital_caption(kwargs['initial_capital'], actual, args[2], kwargs['rebalance_at']),
                         '初始资金 100,000 USDC ｜ 当前总资金 112,169 USDC（12-09 10:15 调仓后）')

    def test_completed_days_use_post_fee_trade_equity_and_quiet_day_mark(self):
        args, _ = self.cached_table()
        trades = {t['date']: t for t in self.trades}
        with (update.ROOT / 'reports/rebalance_table.csv').open() as f:
            original = list(csv.DictReader(f))
        for row, old in zip(args[0], original):
            # Adding capital must not change any pre-existing table values.
            self.assertEqual({k: row[k] for k in old}, old)
            trade = trades.get(row['日期'])
            if trade:
                expected = D(trade['equity_pre']) - D(trade['fee'])
                self.assertEqual(row['总资金'], capital_amount(expected))
        quiet = next(r for r in args[0] if r['日期'] == '2026-12-02')
        mark = next(r for r in self.hourly if r['time_sgt'].startswith('2026-12-03T00:00'))
        self.assertEqual(quiet['总资金'], capital_amount(mark['equity']))
        self.assertEqual(len(args[0]), len(original))

    def test_caption_normal_delayed_and_mark_after_trade(self):
        normal, late, mark = map(lambda s: dt(ms(s)),
                                ['2026-12-09T10:00', '2026-12-09T10:15', '2026-12-09T11:00'])
        for end in (normal, late):
            self.assertIn(f'{end:%m-%d %H:%M} 调仓后', capital_caption(D(100000), D(112169), end, end))
        self.assertIn('12-09 11:00 盯市后；10:15 调仓', capital_caption(D(100000), D(112169), mark, late))
        quiet = capital_caption(D(100000), D(112169), normal)
        self.assertIn('12-09 10:00 盯市后', quiet)
        self.assertNotIn('调仓后', quiet)

    def test_money_rounds_half_up(self):
        for value, expected in [('100000', '100,000'), ('112168.5', '112,169'),
                                ('112169.49', '112,169'), ('99999.5', '100,000')]:
            self.assertEqual(capital_amount(D(value)), expected)

    def test_image_latest_first_without_changing_source_rows(self):
        args, kwargs = self.cached_table()
        rows = args[0]
        original_dates = [r['日期'] for r in rows]
        captured = []

        def inspect_figure(fig, *args, **kwargs):
            table = fig.axes[0].tables[0]
            dates = [table[i, 0].get_text().get_text()
                     for i in range(1, len(table.get_celld()) // 7)]
            texts = [text.get_text() for text in fig.texts]
            captured.append((dates, texts, table[1, 3].get_text().get_text()))
            # The capital summary stays above the table regardless of row order.
            summary = next(text for text in fig.texts if '初始资金' in text.get_text())
            self.assertGreater(summary.get_position()[1], fig.axes[0].get_position().y1)

        with patch('matplotlib.figure.Figure.savefig', autospec=True, side_effect=inspect_figure):
            render_table(rows[-TABLE_MAX_ROWS:], args[1], args[2], **kwargs)
            extended = [dict(rows[-1], 日期=str(date(2026, 11, 1) + timedelta(days=i)))
                        for i in range(TABLE_MAX_ROWS + 5)]
            # Sorting must also work for an input whose dates are not ordered.
            shuffled = extended[::2] + extended[1::2]
            render_table(shuffled, args[1], args[2], **kwargs)

        self.assertEqual([r['日期'] for r in rows], original_dates)
        dates, texts, capital = captured[0]
        self.assertEqual(dates, [day[5:] for day in sorted(original_dates[-TABLE_MAX_ROWS:], reverse=True)])
        self.assertEqual(dates[0], '12-09')
        self.assertEqual(len(dates), TABLE_MAX_ROWS)
        self.assertEqual(capital, '112,169')
        self.assertFalse(any('更早记录略' in t for t in texts))
        dates, texts, _ = captured[1]
        self.assertEqual(dates, [r['日期'][5:] for r in reversed(extended[-TABLE_MAX_ROWS:])])
        self.assertTrue(any('更早记录略' in t for t in texts))


if __name__ == '__main__':
    unittest.main()
