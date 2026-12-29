from datetime import date, timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.myndaris_shop_vacation.tests.common import ShopVacationCommon
from odoo.addons.payment.tests.common import PaymentCommon


@tagged('post_install', '-at_install')
class TestShopVacation(ShopVacationCommon):

    def _set_august(self, **values):
        self.website.write({
            'myndaris_vacation_enabled': True,
            'myndaris_vacation_start': date(2027, 8, 1),
            'myndaris_vacation_end': date(2027, 8, 31),
            **values,
        })

    # === DATES === #

    def test_disabled_by_default(self):
        self.assertFalse(self.website._myndaris_get_vacation())
        self.assertFalse(self.website._myndaris_is_shop_closed())
        self.assertFalse(self.website._myndaris_get_vacation_notice())

    def test_incomplete_or_wrong_dates(self):
        self._set_august(myndaris_vacation_end=False)
        self.assertFalse(self.website._myndaris_get_vacation())
        self._set_august(myndaris_vacation_end=date(2027, 7, 1))
        self.assertFalse(self.website._myndaris_get_vacation())

    def test_company_time_zone(self):
        """August starts and ends in Madrid two hours before than in UTC."""
        self._set_august()
        with freeze_time('2027-07-31 21:59:59'):
            self.assertFalse(self.website._myndaris_is_shop_closed())
            self.assertFalse(self.website._myndaris_get_vacation_notice()['active'])
        with freeze_time('2027-07-31 22:00:00'):
            self.assertTrue(self.website._myndaris_is_shop_closed())
            self.assertTrue(self.website._myndaris_get_vacation_notice()['active'])
        with freeze_time('2027-08-31 21:59:59'):
            self.assertTrue(self.website._myndaris_is_shop_closed())
        with freeze_time('2027-08-31 22:00:00'):
            self.assertFalse(self.website._myndaris_is_shop_closed())
            self.assertFalse(self.website._myndaris_get_vacation_notice())

        self.website.company_id.tz = False
        with freeze_time('2027-07-31 23:59:59'):
            self.assertFalse(self.website._myndaris_is_shop_closed())
        with freeze_time('2027-08-01 00:00:00'):
            self.assertTrue(self.website._myndaris_is_shop_closed())

    def test_public_user(self):
        self._set_august()
        with freeze_time('2027-08-15 12:00:00'):
            website = self.website.with_user(self.public_user)
            self.assertTrue(website._myndaris_get_vacation_notice()['active'])

    def test_other_website(self):
        self._set_vacation()
        other_website = self.env['website'].create({'name': "Other Website"})
        self.assertTrue(self.website._myndaris_is_shop_closed())
        self.assertFalse(other_website._myndaris_is_shop_closed())

    def test_settings(self):
        def save(**values):
            return self.env['res.config.settings'].create({
                'website_id': self.website.id,
                **{f'myndaris_vacation_{name}': value for name, value in values.items()},
            })

        with self.assertRaises(ValidationError):
            save(enabled=True)
        with self.assertRaises(ValidationError):
            save(enabled=True, start=date(2027, 8, 31), end=date(2027, 8, 1))
        with self.assertRaises(ValidationError):
            save(
                enabled=True, mode='delayed', start=date(2027, 8, 1), end=date(2027, 8, 31),
                ship_date=date(2027, 8, 31))

        save(enabled=True, start=date(2027, 8, 1), end=date(2027, 8, 31), tz='Atlantic/Canary')
        self.assertEqual(self.website.myndaris_vacation_end, date(2027, 8, 31))
        self.assertEqual(self.website.company_id.tz, 'Atlantic/Canary')
        # Both dates move to a later period
        save(enabled=True, start=date(2027, 12, 24), end=date(2028, 1, 6))
        self.assertEqual(self.website.myndaris_vacation_start, date(2027, 12, 24))

    def test_settings_suggest_time_zone(self):
        """Odoo leaves the company in UTC when it cannot guess its time zone."""
        self.env.user.tz = 'Atlantic/Canary'
        for company_tz, expected in (
            ('UTC', 'Atlantic/Canary'),
            (False, 'Atlantic/Canary'),
            ('Europe/Madrid', 'Europe/Madrid'),
        ):
            self.website.company_id.tz = company_tz
            settings = self.env['res.config.settings'].new({
                'website_id': self.website.id,
                'myndaris_vacation_enabled': True,
            })
            settings._onchange_myndaris_vacation_enabled()
            self.assertEqual(settings.myndaris_vacation_tz, expected)

    # === TEXTS === #

    @freeze_time('2027-08-15 12:00:00')
    def test_default_texts(self):
        website = self.website.with_context(lang='en_US')
        self._set_august()
        self.assertIn("orders again from September 1, 2027.", website._myndaris_get_vacation_text())
        self.assertFalse(website._myndaris_get_vacation_order_text())

        self._set_august(myndaris_vacation_mode='delayed')
        self.assertIn("ship it from September 1, 2027.", website._myndaris_get_vacation_text())
        self.assertIn("from September 1, 2027.", website._myndaris_get_vacation_order_text())

        self._set_august(myndaris_vacation_ship_date=date(2027, 9, 6))
        self.assertIn("from September 6, 2027.", website._myndaris_get_vacation_order_text())
        # The date of a previous holiday is ignored
        self._set_august(myndaris_vacation_ship_date=date(2027, 1, 10))
        self.assertIn("from September 1, 2027.", website._myndaris_get_vacation_order_text())

    def test_orders_wait_after_the_holiday(self):
        """The notice goes on until orders ship, also if that is some days after the last day."""
        website = self.website.with_context(lang='en_US')

        def get_texts():
            return (
                website._myndaris_get_vacation_text(),
                website._myndaris_get_vacation_order_text(),
            )

        self._set_august(
            myndaris_vacation_mode='delayed', myndaris_vacation_ship_date=date(2027, 9, 6))
        with freeze_time('2027-08-31 21:59:59'):
            for text in get_texts():
                self.assertIn("We are on holiday", text)
                self.assertIn("from September 6, 2027.", text)
        for moment in ('2027-08-31 22:00:00', '2027-09-05 21:59:59'):
            with freeze_time(moment):
                self.assertTrue(website._myndaris_get_vacation_notice()['active'])
                for text in get_texts():
                    self.assertNotIn("holiday", text)
                    self.assertIn("from September 6, 2027.", text)
        with freeze_time('2027-09-05 22:00:00'):
            self.assertFalse(website._myndaris_get_vacation_notice())
            self.assertEqual(get_texts(), ('', ''))

        # The shipping date is not used when customers cannot buy
        self._set_august(myndaris_vacation_mode='closed')
        with freeze_time('2027-08-31 22:00:00'):
            self.assertFalse(website._myndaris_get_vacation_notice())

    @freeze_time('2027-08-15 12:00:00')
    def test_custom_text(self):
        self._set_august(myndaris_vacation_text="Closed {start} - {end}. Back: {back} {other}")
        self.assertEqual(
            self.website.with_context(lang='en_US')._myndaris_get_vacation_text(),
            "Closed August 1, 2027 - August 31, 2027. Back: September 1, 2027 {other}",
        )

    # === CUSTOMERS CANNOT BUY === #

    def test_cart_closed(self):
        line = self.cart.order_line.filtered(lambda sol: sol.product_id == self.product)
        self._set_vacation()
        with self.mock_request(sale_order_id=self.empty_cart.id) as request:
            with self.assertRaises(UserError):
                request.cart._cart_add(product_id=self.product.id, quantity=1)
        self.assertFalse(self.empty_cart.order_line)

        with self.mock_request(sale_order_id=self.cart.id) as request:
            with self.assertRaises(UserError):
                request.cart._cart_add(product_id=self.product.id, quantity=1)
            with self.assertRaises(UserError):
                request.cart._cart_update_line_quantity(line_id=line.id, quantity=6)
            self.assertEqual(line.product_uom_qty, 5)
            request.cart._cart_update_line_quantity(line_id=line.id, quantity=3)
            self.assertEqual(line.product_uom_qty, 3)
            request.cart._cart_update_line_quantity(line_id=line.id, quantity=0)
            self.assertFalse(line.exists())

    def test_cart_open(self):
        for values in (
            {'mode': 'delayed'},
            {'start': 5, 'end': 10},
            {'start': -10, 'end': -5},
        ):
            self._set_vacation(**values)
            self.empty_cart.order_line.unlink()
            with self.mock_request(sale_order_id=self.empty_cart.id) as request:
                request.cart._cart_add(product_id=self.product.id, quantity=1)
            self.assertEqual(self.empty_cart.cart_quantity, 1)

    def test_checkout_closed(self):
        steps = (
            '/shop/address', '/shop/checkout', '/shop/payment', '/shop/payment/transaction')
        with self.mock_request(sale_order_id=self.cart.id) as request:
            checkout = request.env['website.checkout.step']
            for step in steps:
                self.assertNotEqual(
                    checkout.validate_checkout_progress(step, request.cart), '/shop/cart', step)
            self._set_vacation()
            for step in steps:
                self.assertEqual(
                    checkout.validate_checkout_progress(step, request.cart), '/shop/cart', step)
            self._set_vacation(mode='delayed')
            self.assertTrue(request.cart._is_cart_ready_for_checkout())

    def test_quotation_is_not_affected(self):
        self._set_vacation()
        self.assertTrue(self.cart._myndaris_is_purchase_closed())
        self.assertFalse(self._create_so(website_id=False)._myndaris_is_purchase_closed())

    def test_paid_order_is_confirmed(self):
        """A payment that started before the holiday is never lost."""
        self._set_vacation()
        self.cart._validate_order()
        self.assertEqual(self.cart.state, 'sale')

    def test_reorder(self):
        with self.mock_request() as request:
            line = self.cart.order_line[0].with_env(request.env).sudo()
            self.assertTrue(line._is_reorder_allowed())
            self._set_vacation()
            self.assertFalse(line._is_reorder_allowed())

    # === ORDERS SHIP LATER === #

    def _get_confirmation_body(self, order):
        messages = order.message_ids
        order._validate_order()
        order.invalidate_recordset(['message_ids'])
        return ' '.join((order.message_ids - messages).mapped('body'))

    def test_confirmation_email(self):
        self.partner.email = 'customer@example.com'
        self._set_vacation(
            mode='delayed', myndaris_vacation_order_text="<b>We are away</b> until {end}")
        body = self._get_confirmation_body(self.cart)
        self.assertEqual(body.count("&lt;b&gt;We are away&lt;/b&gt; until"), 1)

    def test_deferred_confirmation_email(self):
        """Odoo can send the email later from a scheduled action."""
        self.partner.email = 'customer@example.com'
        self._set_vacation(mode='delayed', myndaris_vacation_order_text="We are away")
        self.cart.action_confirm()
        messages = self.cart.message_ids
        self.cart._send_order_notification_mail(
            self.cart._get_confirmation_template(), allow_deferred_sending=False)
        self.cart.invalidate_recordset(['message_ids'])
        [message] = self.cart.message_ids - messages
        self.assertIn("We are away", message.body)

    def test_confirmation_email_without_line(self):
        self.website.myndaris_vacation_order_text = "We are away"
        # Before the holiday
        self._set_vacation(mode='delayed', start=5, end=10)
        self.assertNotIn("We are away", self._get_confirmation_body(self._create_so()))
        # Customers cannot buy: the order was paid before
        self._set_vacation(mode='closed')
        self.assertNotIn("We are away", self._get_confirmation_body(self._create_so()))
        # Nothing to ship
        self._set_vacation(mode='delayed')
        service_order = self._create_so(order_line=[
            Command.create({'product_id': self.service_product.id}),
        ])
        self.assertNotIn("We are away", self._get_confirmation_body(service_order))
        # Order created by hand
        manual_order = self._create_so(website_id=False)
        self.assertNotIn("We are away", self._get_confirmation_body(manual_order))

    def test_ship_date_saved_on_the_order(self):
        ship_date = fields.Date.today() + timedelta(days=3)
        self._set_vacation(mode='delayed')
        self.cart.action_confirm()
        self.assertEqual(self.cart.myndaris_vacation_ship_date, ship_date)
        # It waits for a wire transfer
        order = self._create_so()
        order.action_quotation_sent()
        self.assertEqual(order.myndaris_vacation_ship_date, ship_date)

        service_order = self._create_so(order_line=[
            Command.create({'product_id': self.service_product.id}),
        ])
        manual_order = self._create_so(website_id=False)
        (service_order + manual_order).action_confirm()
        self.assertFalse(service_order.myndaris_vacation_ship_date)
        self.assertFalse(manual_order.myndaris_vacation_ship_date)

        for values in ({'mode': 'closed'}, {'mode': 'delayed', 'start': 5, 'end': 10}):
            self._set_vacation(**values)
            order = self._create_so()
            order.action_confirm()
            self.assertFalse(order.myndaris_vacation_ship_date)

    def test_ship_date_by_default(self):
        self._set_vacation(mode='delayed')
        self.assertEqual(
            self.website._myndaris_get_vacation()['back'],
            fields.Date.today() + timedelta(days=3),
        )


@tagged('post_install', '-at_install')
class TestShopVacationPartialPayment(ShopVacationCommon, PaymentCommon):

    def test_partially_paid_cart(self):
        """The customer can finish to pay a cart that was paid in part before the holiday."""
        self._set_vacation()
        self.assertTrue(self.cart._myndaris_is_purchase_closed())
        self.assertTrue(self.website._myndaris_get_vacation_notice(self.cart))

        self._create_transaction(
            flow='direct',
            amount=self.cart.amount_total / 2,
            currency_id=self.cart.currency_id.id,
            sale_order_ids=[self.cart.id],
            state='done',
        )
        self.assertTrue(self.cart._is_partially_paid())
        self.assertFalse(self.cart._myndaris_is_purchase_closed())
        self.assertTrue(self.cart._is_cart_ready_for_checkout())
        self.assertFalse(self.website._myndaris_get_vacation_notice(self.cart))
        # The shop is still closed for everything else
        self.assertTrue(self.website._myndaris_get_vacation_notice())

        # When orders ship later, the notice hides nothing
        self._set_vacation(mode='delayed')
        self.assertTrue(self.website._myndaris_get_vacation_notice(self.cart))
