from datetime import date, datetime
from zoneinfo import ZoneInfo

from odoo.tests import BaseCase, tagged

from ..tools import group_by_day, merge_intervals, round_up


@tagged('-at_install', 'post_install')
class TestTools(BaseCase):

    def _at(self, value):
        return datetime.fromisoformat(value).replace(tzinfo=ZoneInfo('Europe/Madrid'))

    def test_round_up(self):
        self.assertEqual(round_up(self._at('2026-08-16T23:59:59.999999')), self._at('2026-08-17T00:00:00'))
        self.assertEqual(round_up(self._at('2026-08-16T23:59:00')), self._at('2026-08-17T00:00:00'))
        self.assertEqual(round_up(self._at('2026-08-16T14:00:00')), self._at('2026-08-16T14:00:00'))

    def test_merge_intervals(self):
        """ The hours before and after midnight are joined and the leftovers of a second disappear. """
        self.assertEqual(
            merge_intervals([
                (self._at('2026-08-15T00:00:00'), self._at('2026-08-15T02:00:00')),
                (self._at('2026-08-14T20:00:00'), self._at('2026-08-14T23:59:59.999999')),
                (self._at('2026-08-16T23:59:59'), self._at('2026-08-16T23:59:59.999999')),
            ]),
            [(self._at('2026-08-14T20:00:00'), self._at('2026-08-15T02:00:00'))])

    def test_group_by_day(self):
        days = group_by_day([
            (self._at('2026-08-14T20:00:00'), self._at('2026-08-15T02:00:00')),
            (self._at('2026-08-16T00:00:00'), self._at('2026-08-18T01:00:00')),
        ])
        self.assertEqual(days, {
            date(2026, 8, 14): [(datetime(2026, 8, 14, 20), datetime(2026, 8, 15, 2))],
            date(2026, 8, 16): [(datetime(2026, 8, 16), datetime(2026, 8, 17))],
            date(2026, 8, 17): [(datetime(2026, 8, 17), datetime(2026, 8, 18))],
            date(2026, 8, 18): [(datetime(2026, 8, 18), datetime(2026, 8, 18, 1))],
        })
