from datetime import date, datetime
from unittest.mock import patch

from freezegun import freeze_time

from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.myndaris_dispatch_timer.tests.common import DispatchCommon

# Monday at 10:00 in Madrid
MORNING = '2027-01-04 09:00:00'


@tagged('post_install', '-at_install')
class TestDeliveryMethods(DispatchCommon):
    """Odoo shows the estimated dates of each delivery method in the checkout: the message of the shop
    must say the same."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['delivery.carrier'].search([]).is_published = False
        cls.carrier = cls.env['delivery.carrier'].create({
            'name': "Parcel service",
            'product_id': cls.env['product.product'].create({'name': "Delivery", 'type': 'service'}).id,
            'sequence': 1,
            'is_published': True,
            'enable_delivery_estimate': True,
            'delivery_estimate_lead_days': 3,
            'delivery_estimate_range_days': 2,
            'delivery_calendar_id': cls.company.resource_calendar_id.id,
        })
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.env['res.partner'].create({
                'name': "Customer", 'country_id': cls.spain.id}).id,
            'website_id': cls.website.id,
            'company_id': cls.company.id,
            'order_line': [Command.create({'product_id': cls.template.product_variant_id.id})],
        })

    def _get_arrival(self, moment=MORNING, **options):
        with freeze_time(moment):
            estimate = self.timetable._get_estimate(website=self.website, **options)
            days = self.carrier._get_estimate_delivery_days()
        return estimate, (estimate['arrival_from'], estimate['arrival_to']), days

    def test_same_dates_as_in_the_checkout(self):
        _estimate, arrival, days = self._get_arrival()
        self.assertEqual([day.isoformat() for day in arrival], [days[0], days[-1]])
        self.assertEqual(arrival, (date(2027, 1, 7), date(2027, 1, 11)))
        self.timetable.use_delivery_methods = False
        self.assertEqual(self._get_arrival()[1], (date(2027, 1, 5), date(2027, 1, 6)))
        self.timetable.use_delivery_methods = True
        self.carrier.enable_delivery_estimate = False
        self.assertEqual(self._get_arrival()[1], (date(2027, 1, 5), date(2027, 1, 6)))

    def test_preview_of_another_day(self):
        with freeze_time('2026-12-10 09:00:00'):
            estimate = self.timetable._get_estimate(
                now=datetime(2027, 1, 4, 9), website=self.website)
        self.assertEqual(estimate['arrival_from'], date(2027, 1, 7))
        self.assertEqual(estimate['arrival_to'], date(2027, 1, 11))

    def test_method_that_does_not_deliver_to_the_customer(self):
        self.carrier.country_ids = self.portugal
        self.assertEqual(
            self._get_arrival(country=self.spain)[1], (date(2027, 1, 5), date(2027, 1, 6)))
        self.assertEqual(
            self._get_arrival(country=self.portugal)[1], (date(2027, 1, 7), date(2027, 1, 11)))
        self.carrier.write({'country_ids': False, 'is_published': False})
        self.assertEqual(self._get_arrival()[1], (date(2027, 1, 5), date(2027, 1, 6)))

    def test_no_arrival_before_the_dispatch(self):
        estimate, arrival, _days = self._get_arrival(preparation=10)
        self.assertEqual(estimate['dispatch'], date(2027, 1, 18))
        self.assertEqual(arrival, (None, None))

    def test_day_chosen_in_the_checkout(self):
        with freeze_time(MORNING):
            self.order._set_delivery_method(self.carrier)
            self.assertEqual(self.order.commitment_date.date(), date(2027, 1, 7))
            self.order.commitment_date = '2027-01-08'
            self.assertIn(
                "Estimated arrival: Friday, January 8.",
                self._to_text(self.order._myndaris_dt_render_cart()))
            self.order.action_confirm()
        self.assertEqual(self.order.myndaris_dt_arrival_from, date(2027, 1, 8))
        self.assertEqual(self.order.myndaris_dt_arrival_to, date(2027, 1, 8))
        self.assertIn("January 8", self.order._myndaris_dt_get_estimate_texts()['arrival'])

    def test_product_page_after_choosing_a_method(self):
        """It says the same as the cart, and not the dates of the first method of the list."""
        express = self.carrier.copy({
            'name': "Express", 'sequence': 2, 'is_published': True,
            'delivery_estimate_lead_days': 1, 'delivery_estimate_range_days': 0})
        with freeze_time(MORNING), patch.object(
            type(self.website), '_myndaris_dt_get_cart', lambda website: self.order,
        ):
            self.assertIn(
                "Thursday, January 7 – Monday, January 11",
                self._to_text(self.template._myndaris_dt_render(self.website)))
            self.order._set_delivery_method(express)
            for html in (
                self.template._myndaris_dt_render(self.website),
                self.order._myndaris_dt_render_cart(),
            ):
                self.assertIn("Estimated arrival: Tuesday, January 5.", self._to_text(html))

    def test_order_with_a_date_before_the_dispatch(self):
        """The customer only sees the date of Odoo, which the business has to check."""
        self.template.write({'myndaris_dt_mode': 'days', 'myndaris_dt_days': 10})
        with freeze_time(MORNING):
            self.order._set_delivery_method(self.carrier)
            self.order.action_confirm()
        self.assertEqual(self.order.myndaris_dt_dispatch_date, date(2027, 1, 18))
        self.assertEqual(self.order._myndaris_dt_get_estimate_texts(), {})
