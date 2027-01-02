from datetime import date, datetime, timedelta

from freezegun import freeze_time

from odoo.api import call_kw
from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import Form, tagged

from odoo.addons.myndaris_dispatch_timer.tests.common import DispatchCommon

# Monday at 10:00 in Madrid
MORNING = '2027-01-04 09:00:00'
AFTERNOON = '2027-01-04 15:00:00'


@tagged('post_install', '-at_install')
class TestDispatchOrders(DispatchCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env['res.partner'].create({
            'name': "Customer", 'country_id': cls.spain.id, 'email': "customer@example.com"})
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.customer.id,
            'website_id': cls.website.id,
            'company_id': cls.company.id,
            'order_line': [Command.create({
                'product_id': cls.template.product_variant_id.id, 'product_uom_qty': 2})],
        })

    def _get_kind(self):
        return self.order._myndaris_dt_get_status(self.timetable)['kind']

    def _add_product(self, **values):
        template = self.env['product.template'].create({'name': "Other", 'type': 'consu', **values})
        self.order.order_line = [Command.create({'product_id': template.product_variant_id.id})]
        return template

    def test_cart_waits_for_the_slowest_product(self):
        self._add_product(myndaris_dt_mode='days', myndaris_dt_days=3)
        self.assertEqual(
            self.order._myndaris_dt_get_status(self.timetable), {'kind': 'ship', 'days': 3})

    def test_cart_with_a_product_without_date(self):
        other = self._add_product(myndaris_dt_mode='text', myndaris_dt_text="Ask us")
        self.assertEqual(self._get_kind(), 'undated')
        self.assertIn("have no dispatch date yet", self.order._myndaris_dt_render_cart())
        self.timetable.show_undated = False
        self.assertFalse(self.order._myndaris_dt_render_cart())
        other.myndaris_dt_mode = 'none'
        self.assertEqual(self._get_kind(), 'hidden', "The business does not want to say anything")
        other.type = 'service'
        self.assertEqual(self._get_kind(), 'ship', "Services do not delay the order")

    def test_cart_with_a_combo(self):
        """The days of the combo count, and not only the ones of its products."""
        combo = self._create_combo(self.template)
        combo.write({'myndaris_dt_mode': 'days', 'myndaris_dt_days': 5})
        self.order.order_line = [Command.create({'product_id': combo.product_variant_id.id})]
        self.assertEqual(
            self.order._myndaris_dt_get_status(self.timetable), {'kind': 'ship', 'days': 5})

    def test_cart_without_products_to_ship(self):
        self.template.type = 'service'
        self.assertEqual(self._get_kind(), 'service')
        self.order.order_line.unlink()
        self.assertEqual(self._get_kind(), 'hidden')

    def test_cart_to_a_destination_with_other_days(self):
        self.timetable.zone_ids = [Command.create({
            'name': "Spain", 'country_ids': [Command.set(self.spain.ids)],
            'transit_min': 5, 'transit_max': 5})]
        with freeze_time(MORNING):
            text = self._to_text(self.order._myndaris_dt_render_cart())
        self.assertIn("Estimated arrival (Spain): Monday, January 11.", text)

    def test_save_estimate(self):
        with freeze_time(MORNING):
            self.order.action_confirm()
        self.assertEqual(self.order.myndaris_dt_dispatch_date, date(2027, 1, 4))
        self.assertEqual(self.order.myndaris_dt_arrival_from, date(2027, 1, 5))
        self.assertEqual(self.order.myndaris_dt_arrival_to, date(2027, 1, 6))
        texts = self.order._myndaris_dt_get_estimate_texts()
        self.assertEqual(self._to_text(texts['dispatch']), "Monday, January 4")
        self.assertEqual(self._to_text(texts['arrival']), "Tuesday, January 5 – Wednesday, January 6")

    def test_estimate_is_not_saved(self):
        """Neither in the orders of a salesperson, nor without a date, nor if it is turned off."""
        manual_order = self.order.copy({'website_id': False})
        undated_order = self.order.copy()
        undated_order.order_line.product_id.product_tmpl_id.myndaris_dt_mode = 'none'
        (manual_order | undated_order).action_confirm()
        self.template.myndaris_dt_mode = 'auto'
        self.timetable.in_orders = False
        self.order.action_confirm()
        for order in (manual_order, undated_order, self.order):
            self.assertFalse(order.myndaris_dt_dispatch_date)
            self.assertEqual(order._myndaris_dt_get_estimate_texts(), {})

    def test_date_of_the_salesperson_is_kept(self):
        self.order.myndaris_dt_dispatch_date = '2027-01-15'
        with freeze_time(MORNING):
            self.order.action_confirm()
        self.assertEqual(self.order.myndaris_dt_dispatch_date, date(2027, 1, 15))
        with self.assertRaises(ValidationError):
            self.order.myndaris_dt_arrival_from = '2027-01-14'

    def test_salesperson_adds_a_date(self):
        with Form(self.order) as form:
            form.myndaris_dt_dispatch_date = '2027-01-15'
        self.assertEqual(self.order.myndaris_dt_dispatch_date, date(2027, 1, 15))

    def _add_payment(self, state, moment):
        # The methods are not active until a provider is.
        method = self.env['payment.method'].with_context(active_test=False).search([], limit=1)
        transaction = self.env['payment.transaction'].sudo().create({
            'provider_id': self.env['payment.provider'].search([], limit=1).id,
            'payment_method_id': method.id,
            'reference': f"dispatch-test-{state}",
            'state': state,
            'amount': self.order.amount_total,
            'currency_id': self.order.currency_id.id,
            'partner_id': self.customer.id,
            'sale_order_ids': [Command.set(self.order.ids)],
        })
        self.env.cr.execute(
            "UPDATE payment_transaction SET create_date = %s WHERE id = %s", [moment, transaction.id])
        transaction.invalidate_recordset(['create_date'])

    def test_payment_started_before_the_cutoff(self):
        now = datetime(2027, 1, 4, 13, 5)
        self._add_payment('done', now - timedelta(minutes=10))
        with freeze_time(now):
            self.order._myndaris_dt_save_estimate()
        self.assertEqual(self.order.myndaris_dt_dispatch_date, date(2027, 1, 4))

    def test_payment_started_long_before_the_cutoff(self):
        now = datetime(2027, 1, 4, 13, 5)
        self._add_payment('done', now - timedelta(minutes=60))
        with freeze_time(now):
            self.order._myndaris_dt_save_estimate()
        self.assertEqual(self.order.myndaris_dt_dispatch_date, date(2027, 1, 5))

    def test_failed_payment_before_the_cutoff(self):
        """Only the payment that places the order counts, not the previous attempts."""
        now = datetime(2027, 1, 4, 13, 20)
        self._add_payment('error', now - timedelta(minutes=25))
        self._add_payment('draft', now - timedelta(minutes=23))
        self._add_payment('done', now - timedelta(minutes=2))
        with freeze_time(now):
            self.order._myndaris_dt_save_estimate()
        self.assertEqual(self.order.myndaris_dt_dispatch_date, date(2027, 1, 5))

    def test_messages_of_the_external_api(self):
        """XML-RPC can send the id of the new message, but not its record."""
        result = call_kw(
            self.env['sale.order'], 'message_post', [self.order.ids], {'body': "Hello"})
        self.assertIsInstance(result, int)

    def test_agreed_delivery_date_wins(self):
        with freeze_time(AFTERNOON):
            self.order.action_confirm()
            self.assertTrue(self.order._myndaris_dt_get_estimate_texts())
            self.order.commitment_date = '2027-01-20 10:00:00'
            self.assertEqual(self.order._myndaris_dt_get_estimate_texts(), {})

    def test_wire_transfer(self):
        self.order.action_quotation_sent()
        self.assertTrue(self.order._myndaris_dt_is_waiting_for_payment())
        self.assertFalse(self.order.myndaris_dt_dispatch_date)

    def test_confirmation_email(self):
        with freeze_time(MORNING):
            self.order.with_context(send_email=True).action_confirm()
        message = self.order.message_ids.filtered(lambda message: "Estimated dispatch" in (message.body or ''))
        self.assertEqual(len(message), 1)
        self.assertIn("Monday, January 4", message.body)
        text = self._to_text(message.body)
        self.assertLess(text.index("Hello"), text.index("Estimated dispatch"))
        self.assertNotRegex(message.body, r'(<br\s*/?>\s*){3}', "Only one empty line around the dates")
        other_order = self.order.copy()
        self.timetable.in_email = False
        other_order.with_context(send_email=True).action_confirm()
        self.assertNotIn(
            "Estimated dispatch", ''.join(body or '' for body in other_order.message_ids.mapped('body')))
