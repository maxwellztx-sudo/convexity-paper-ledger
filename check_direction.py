#!/usr/bin/env python3
"""Offline daily.csv direction check; malformed or missing positions fail closed."""
import argparse
import csv
import sys
from decimal import Decimal
from pathlib import Path

from ledger_core import check_direction


def positions(text):
    text = text.strip()
    if text == 'FLAT':
        return {}
    if not text:
        raise ValueError('missing position')
    result = {}
    for item in text.replace(';', ' ').split():
        coin, value = item.strip().split(':')
        size = Decimal(value)
        if not size.is_finite() or coin in result:
            raise ValueError('invalid position')
        result[coin] = size
    return result


def check_file(path):
    count = 0
    with Path(path).open(newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            try:
                virtual = positions(row['position'])
                vault = positions(row['vault_position'])
                for coin in virtual.keys() | vault.keys():
                    check_direction(virtual.get(coin, Decimal(0)), vault.get(coin, Decimal(0)))
            except (ValueError, KeyError, ArithmeticError) as exc:
                raise ValueError(f"{row.get('date_sgt', '?')}: {exc}") from exc
            count += 1
    if not count:
        raise ValueError('no daily rows')
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', nargs='?', default=Path(__file__).with_name('daily.csv'))
    args = parser.parse_args()
    try:
        print(f'PASS: {check_file(args.path)} daily rows')
        return 0
    except (OSError, ValueError) as exc:
        print(f'FAIL: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
