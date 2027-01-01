from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import ClubCommon


@tagged('post_install', '-at_install')
class TestClubType(ClubCommon):

    def test_calendar_periods(self):
        self.adult.write({'period_type': 'calendar', 'period_months': '12', 'start_month': '9'})
        first_day = date(2020, 1, 15)
        self.assertEqual(
            self.adult._get_period(first_day, date(2027, 3, 10)), (date(2026, 9, 1), date(2027, 8, 31)))
        self.assertEqual(
            self.adult._get_period(first_day, date(2027, 9, 1)), (date(2027, 9, 1), date(2028, 8, 31)))
        self.adult.write({'period_months': '3', 'start_month': '1'})
        self.assertEqual(
            self.adult._get_period(first_day, date(2027, 6, 30)), (date(2027, 4, 1), date(2027, 6, 30)))

    def test_periods_from_joining_date(self):
        self.adult.write({'period_type': 'joining', 'period_months': '1'})
        first_day = date(2027, 1, 31)
        self.assertEqual(self.adult._get_period(first_day, first_day), (first_day, date(2027, 2, 27)))
        self.assertEqual(self.adult._get_period(first_day, date(2027, 2, 28)), (date(2027, 2, 28), date(2027, 3, 30)))
        self.assertEqual(self.adult._get_period(first_day, date(2027, 3, 31)), (date(2027, 3, 31), date(2027, 4, 29)))

    def test_prorate(self):
        start, end = date(2027, 1, 1), date(2027, 12, 31)
        self.assertEqual(self.adult._get_period_fee(date(2027, 10, 20), start, end), 60)
        self.adult.prorate = True
        self.assertEqual(self.adult._get_period_fee(date(2027, 10, 20), start, end), 15)
        self.assertEqual(self.adult._get_period_fee(start, start, end), 60)

    def test_values_are_checked(self):
        with self.assertRaises(ValidationError):
            self.adult.fee = -1
        with self.assertRaises(ValidationError):
            self.adult.age_to = 5

    def test_card_text_can_be_read(self):
        self.adult.color = '#0E7C6F'
        self.assertEqual(self.adult._get_card_colors(), ('#0E7C6F', '#FFFFFF'))
        self.adult.color = '#F2C14E'
        self.assertEqual(self.adult._get_card_colors(), ('#F2C14E', '#000000'))
        self.adult.color = 'red;"'
        self.assertEqual(self.adult._get_card_colors(), ('#0E7C6F', '#FFFFFF'))

    def test_ready_to_use(self):
        types = self.env.ref('myndaris_club_members.type_adult') | self.env.ref('myndaris_club_members.type_honorary')
        self.assertTrue(all(club_type.product_id for club_type in types))
        self.assertFalse(types.product_id.taxes_id)
