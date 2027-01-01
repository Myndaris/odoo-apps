from datetime import timedelta

from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import tagged

from .common import START, RentalCommon


@tagged('post_install', '-at_install')
class TestRentalPrice(RentalCommon):

    def test_days_with_grace_minutes(self):
        booking = self._create_booking(days=2)
        self.assertEqual(booking.days, 2)
        booking.date_end = START + timedelta(days=2, minutes=59)
        self.assertEqual(booking.days, 2, "The grace minutes do not start another day")
        booking.date_end = START + timedelta(days=2, minutes=60)
        self.assertEqual(booking.days, 3)

    def test_price_by_days_and_weeks(self):
        for days, price in ((1, 50), (5, 250), (6, 300), (7, 300), (9, 400), (13, 600), (14, 600)):
            booking = self._create_booking(days=days)
            self.assertEqual(booking.rental_amount, price, f"Price of {days} days")
            self.assertEqual(booking.km_included, 200 * days)
        self.assertEqual(booking.deposit_amount, 300)

    def test_season_changes_only_its_days(self):
        self.env['myndaris.rental.season'].create({
            'name': "High", 'date_from': '2025-12-28', 'date_to': '2026-01-02', 'every_year': True,
            'percentage': 50, 'rate_ids': [Command.set(self.rate.ids)]})
        booking = self._create_booking(start=START.replace(month=12, day=30), days=2)
        self.assertEqual(booking.rental_amount, 150)
        booking = self._create_booking(start=START.replace(month=1, day=2), days=2)
        self.assertEqual(booking.rental_amount, 125, "Only the first day is in the season")
        self.assertEqual(self._create_booking(days=2).rental_amount, 100)

    def test_extras_and_agreed_price(self):
        booking = self._create_booking(days=12, extra_ids=[Command.create({
            'kind': 'extra', 'extra_id': self.extra.id, 'quantity': 2})])
        self.assertEqual(booking.extra_ids.amount, 100, "Ten days are charged at most")
        booking.rental_amount = 400
        self.assertEqual(booking.amount_untaxed, 500)
        booking.date_end = START + timedelta(days=2)
        self.assertEqual(booking.rental_amount, 100, "Other dates, the price of the rate again")
        self.assertEqual(booking.extra_ids.amount, 20)

    def test_one_agreed_value_does_not_empty_the_others(self):
        booking = self._create_booking(days=2)
        details = booking.price_details
        self.assertTrue(details)
        values = {
            name: booking[name] for name in ('price_km', 'price_fuel', 'price_late_hour', 'deposit_amount')}
        self.assertTrue(all(values.values()))
        agreed = self._create_booking(start=START + timedelta(days=10), days=2, rental_amount=90, price_km=1)
        self.assertEqual(agreed.rental_amount, 90)
        self.assertEqual(agreed.price_details, details)
        self.assertEqual(
            {name: agreed[name] for name in values}, {**values, 'price_km': 1})
        charge = self.env['myndaris.rental.charge'].create({
            'booking_id': agreed.id, 'kind': 'extra', 'extra_id': self.extra.id, 'price_unit': 3})
        self.assertEqual((charge.name, charge.price_unit), (self.extra.name, 3))

    def test_negative_rate_is_refused(self):
        with self.assertRaises(ValidationError):
            self.rate.price_day = -1
