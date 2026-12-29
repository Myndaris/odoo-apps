from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged

from odoo.addons.website_sale.tests.common import WebsiteSaleCommon

MODULE = 'odoo.addons.myndaris_withdrawal_button.models.withdrawal_request'


@tagged('post_install', '-at_install')
class TestWithdrawalRequest(WebsiteSaleCommon):
    _test_user_groups = None  # keep the superuser environment in the test methods

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner.email = "Customer@Example.com"
        cls.salesman = new_test_user(
            cls.env, login='withdrawal_salesman', groups='sales_team.group_sale_salesman',
            company_id=cls.website.company_id.id,
            company_ids=[Command.set(cls.website.company_id.ids)])
        cls.other_salesman = new_test_user(
            cls.env, login='withdrawal_other', groups='sales_team.group_sale_salesman',
            company_id=cls.website.company_id.id,
            company_ids=[Command.set(cls.website.company_id.ids)])
        cls.website.write({
            'withdrawal_enabled': True,
            'withdrawal_period_days': 14,
            'withdrawal_margin_days': 0,
            'withdrawal_user_id': cls.salesman.id,
        })
        # A service has no delivery: the period counts from the order date.
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.partner.id,
            'website_id': cls.website.id,
            'order_line': [Command.create({'product_id': cls.service_product.id})],
        })
        cls.order.action_confirm()

    def _submit(self, **values):
        return self.env['myndaris.withdrawal.request'].sudo()._submit_withdrawal({
            'customer_name': "Test Partner",
            'email': 'customer@example.com',
            'order_reference': self.order.name,
            'details': '',
            'order_id': self.order.id,
            'website_id': self.website.id,
            'company_id': self.website.company_id.id,
            'lang': 'en_US',
            'timezone': 'Europe/Madrid',
            **values,
        })

    def test_deadline(self):
        # Monday 5 January 2026 + 14 days = Monday 19, which counts in full.
        self.order.date_order = datetime(2026, 1, 5, 10, 0)
        self.assertEqual(self.order._get_withdrawal_deadline(), datetime(2026, 1, 20, 23, 59, 59))
        # Saturday 24 January is extended to Monday 26.
        self.order.date_order = datetime(2026, 1, 10, 10, 0)
        self.assertEqual(self.order._get_withdrawal_deadline(), datetime(2026, 1, 27, 23, 59, 59))
        self.website.withdrawal_margin_days = 3
        self.assertEqual(self.order._get_withdrawal_deadline(), datetime(2026, 1, 28, 23, 59, 59))

    def test_deadline_of_order_placed_during_holiday(self):
        """The period does not start before the shipping date that the customer was told."""
        if 'myndaris_vacation_ship_date' not in self.env['sale.order']._fields:
            self.skipTest("myndaris_shop_vacation is not installed")
        self.order.date_order = datetime(2026, 1, 5, 10, 0)
        # Monday 2 February 2026 + 14 days = Monday 16, which counts in full.
        self.order.myndaris_vacation_ship_date = date(2026, 2, 2)
        self.assertEqual(self.order._get_withdrawal_deadline(), datetime(2026, 2, 17, 23, 59, 59))
        # The order was confirmed later, for example when the wire transfer arrived.
        self.order.myndaris_vacation_ship_date = date(2026, 1, 2)
        self.assertEqual(self.order._get_withdrawal_deadline(), datetime(2026, 1, 20, 23, 59, 59))

    def test_availability(self):
        self.assertTrue(self.order._is_withdrawal_available())
        self.order.date_order = fields.Datetime.now() - timedelta(days=60)
        self.assertFalse(self.order._is_withdrawal_available())
        self.order.date_order = fields.Datetime.now()
        self.website.withdrawal_enabled = False
        self.assertFalse(self.order._is_withdrawal_available())
        self.website.withdrawal_enabled = True
        self.assertFalse(self.cart._is_withdrawal_available(), "A cart is not a contract")
        self.order.website_id = False
        self.assertFalse(self.order._is_withdrawal_available(), "The order was not placed online")

    def test_pending_delivery_keeps_the_button(self):
        if 'picking_ids' not in self.env['sale.order']._fields:
            self.skipTest("sale_stock is not installed")
        order = self._create_so()
        order.action_confirm()
        if not order.picking_ids:
            self.skipTest("The order has no delivery")
        order.date_order = fields.Datetime.now() - timedelta(days=60)
        self.assertFalse(order._get_withdrawal_deadline())
        self.assertTrue(order._is_withdrawal_available())

    def test_pending_previous_step_keeps_the_button(self):
        """With two steps, the delivery to the customer does not exist until the pick is done."""
        if 'picking_ids' not in self.env['sale.order']._fields:
            self.skipTest("sale_stock is not installed")
        order = self._create_so()
        order.warehouse_id.delivery_steps = 'pick_ship'
        order.action_confirm()
        pick = order.picking_ids
        if not pick:
            self.skipTest("The order has no delivery")
        self.assertEqual(len(pick), 1)
        self.assertNotEqual(pick.location_dest_id.usage, 'customer')
        order.date_order = fields.Datetime.now() - timedelta(days=60)
        self.assertFalse(order._get_withdrawal_deadline())
        self.assertTrue(order._is_withdrawal_available())

        def finish(picking):
            for move in picking.move_ids:
                move.write({'quantity': move.product_uom_qty, 'picked': True})
            picking._action_done()
            self.assertEqual(picking.state, 'done')

        finish(pick)
        delivery = order.picking_ids - pick
        self.assertEqual(delivery.location_dest_id.usage, 'customer')
        self.assertFalse(order._get_withdrawal_deadline())
        finish(delivery)
        self.assertEqual(order._get_withdrawal_start(), delivery.date_done)
        self.assertTrue(order._is_withdrawal_available())

    def test_reference_format(self):
        SaleOrder = self.env['sale.order'].sudo()
        references = (
            'S00012', '#s00012', 'SO/2026/00012', 'WEB-12', 'S 00012', 'PEDIDO-2026-00012', self.order.name)
        for reference in references:
            with self.subTest(reference=reference):
                self.assertTrue(SaleOrder._is_withdrawal_reference_valid(self.website, reference))
        texts = (
            '', '#', 'UNKNOWN', 'premios-tienda.com', 'S00012 premios-tienda.com', 'https://a.com/1',
            'Win 500 EUR today', 'a@b.com1', 'WEB.S.00012', 'LLAMA-AL-900123456 PREMIO-500EUR',
            'CALL-900-123-456 YOU-WON-500-EUR', 'CALL-900-123-456-YOU-WON', 'S00012 PRIZE')
        for reference in texts:
            with self.subTest(reference=reference):
                self.assertFalse(SaleOrder._is_withdrawal_reference_valid(self.website, reference))
        # The shop has its own numbering: the format is valid, even if the number does not exist.
        self.order.name = 'WEB.S.00007'
        self.assertTrue(SaleOrder._is_withdrawal_reference_valid(self.website, 'web.s.12'))
        self.assertFalse(SaleOrder._is_withdrawal_reference_valid(self.website, 'premios.s.12'))

    def test_find_order(self):
        SaleOrder = self.env['sale.order'].sudo()
        name = self.order.name
        self.assertEqual(
            SaleOrder._find_withdrawal_order(self.website, f" #{name.lower()} ", 'CUSTOMER@example.com'),
            self.order)
        self.assertFalse(
            SaleOrder._find_withdrawal_order(self.website, name, 'someone@example.com'),
            "The number is not enough")
        self.assertEqual(
            SaleOrder._find_withdrawal_order(
                self.website, name, 'someone@example.com', partner=self.partner),
            self.order)

    def test_submit(self):
        withdrawal = self._submit(details="Only <b>one</b> product")
        self.assertRegex(withdrawal.name, r'^WD\d+$')
        self.assertEqual(withdrawal.state, 'new')
        self.assertEqual(withdrawal.user_id, self.salesman)
        self.assertFalse(withdrawal.is_late)
        self.assertEqual(withdrawal.activity_ids.user_id, self.salesman)
        self.assertEqual(self.order.withdrawal_request_count, 1)

        self.assertTrue(withdrawal.acknowledged_at)
        mail = self.env['mail.mail'].sudo().search([
            ('model', '=', withdrawal._name), ('res_id', '=', withdrawal.id),
            ('email_to', '=', 'customer@example.com'),
        ])
        self.assertEqual(len(mail), 1)
        self.assertIn(self.order.name, mail.body_html)
        self.assertIn('(Europe/Madrid)', mail.body_html)
        self.assertNotIn('<b>one</b>', mail.body_html, "The text of the customer must be escaped")

        withdrawal.action_done()
        self.assertEqual(withdrawal.state, 'done')
        self.assertFalse(withdrawal.activity_ids)

    def test_submit_twice(self):
        withdrawal = self._submit()
        self.assertEqual(self._submit(), withdrawal, "A double click must not create two requests")
        self.assertNotEqual(self._submit(details="Something else"), withdrawal)

    def _get_mails(self, withdrawal, email=None):
        """Return the e-mails of the request, by default the ones to the address of the customer."""
        return self.env['mail.mail'].sudo().search([
            ('model', '=', withdrawal._name), ('res_id', '=', withdrawal.id),
            ('email_to', '=', email or withdrawal.email),
        ])

    def _get_mail_text(self, withdrawal, email=None):
        return ' '.join(str(mail.body_html) for mail in self._get_mails(withdrawal, email))

    def test_acknowledgement_details(self):
        """The free text only goes to an address of the order, or when the team sends it."""
        details = "Cheap offers at https://example.com"
        self.assertIn("Cheap offers", self._get_mail_text(self._submit(details=details)))
        for values, reason in (
            ({'order_reference': 'UNKNOWN', 'order_id': False, 'email': 'guest@example.com'},
             "do not match any order"),
            ({'email': 'someone@example.com'}, "this address is not the one of the order"),
        ):
            with self.subTest(values=values):
                withdrawal = self._submit(details=details, **values)
                self.assertFalse(withdrawal.email_matches_order)
                self.assertEqual(withdrawal.details, details)
                self.assertTrue(withdrawal.acknowledged_at)
                text = self._get_mail_text(withdrawal)
                self.assertIn(reason, ' '.join(text.split()))
                self.assertNotIn("Hello Test Partner", ' '.join(text.split()))
                self.assertNotIn(withdrawal.order_reference, self._get_mails(withdrawal).subject)
                self.assertNotIn("Cheap offers", text)
                withdrawal.action_send_acknowledgement()
                self.assertIn("Cheap offers", self._get_mail_text(withdrawal))

    def test_acknowledgement_copy(self):
        """Another address with access to the order: the one of the order gets the complete copy."""
        withdrawal = self._submit(details="Only the chair", email='someone@example.com')
        self.assertEqual(len(self._get_mails(withdrawal)), 1)
        self.assertEqual(len(self._get_mails(withdrawal, 'customer@example.com')), 1)
        self.assertIn("Only the chair", self._get_mail_text(withdrawal, 'customer@example.com'))

        self.assertEqual(len(self._get_mails(self._submit(details="The table"))), 1, "Never twice")
        unknown = self._submit(
            order_reference='UNKNOWN', order_id=False, email='guest@example.com')
        self.assertFalse(self._get_mails(unknown, 'customer@example.com'))
        with patch(f'{MODULE}.MAX_PER_ORDER_DAY', 1):
            other = self._submit(details="The lamp", email='someone@example.com')
        self.assertTrue(other.acknowledged_at)
        self.assertFalse(self._get_mails(other, 'customer@example.com'))

    def test_acknowledgement_recipients(self):
        """The address given by the customer is used, never the contact of the order instead."""
        template = self.env.ref(
            'myndaris_withdrawal_button.mail_template_withdrawal_acknowledgement')
        self.assertFalse(template.use_default_to)

        def check_recipients(withdrawal, expected):
            mails = self.env['mail.mail'].sudo().search([
                ('model', '=', withdrawal._name), ('res_id', '=', withdrawal.id)])
            self.assertNotIn(self.partner, mails.recipient_ids)
            # The notifications to the team have no email_to.
            acknowledgements = mails.filtered('email_to')
            self.assertFalse(acknowledgements.recipient_ids)
            self.assertEqual(sorted(acknowledgements.mapped('email_to')), expected)

        # The second time, as if someone had edited the template.
        for use_default_to in (False, True):
            with self.subTest(use_default_to=use_default_to):
                template.use_default_to = use_default_to
                details = f"Default recipients: {use_default_to}"
                check_recipients(self._submit(details=details), ['customer@example.com'])
                check_recipients(
                    self._submit(details=details, email='someone@example.com'),
                    ['customer@example.com', 'someone@example.com'])

                # The team finds the order later and sends the acknowledgement again.
                withdrawal = self._submit(
                    details=details, order_reference='UNKNOWN', order_id=False,
                    email='guest@example.com')
                withdrawal.order_id = self.order
                withdrawal.action_send_acknowledgement()
                check_recipients(withdrawal, ['guest@example.com', 'guest@example.com'])

    def test_limit_unmatched_per_address(self):
        with patch(f'{MODULE}.MAX_UNMATCHED_PER_ADDRESS_DAY', 2):
            fakes = [
                self._submit(order_reference=f'UNKNOWN{i}', order_id=False) for i in range(3)]
            self.assertEqual([bool(fake.acknowledged_at) for fake in fakes], [True, True, False])
            self.assertTrue(fakes[2].activity_ids, "The statement counts and the team is warned")
            self.assertFalse(self._get_mail_text(fakes[2]))
            other = self._submit(
                order_reference='UNKNOWN', order_id=False, email='someone@example.com')
            self.assertTrue(other.acknowledged_at)
            self.assertTrue(
                self._submit().acknowledged_at, "False statements must not affect the real customer")

    def test_limit_unmatched_per_hour(self):
        with patch(f'{MODULE}.MAX_UNMATCHED_PER_HOUR', 1):
            fakes = [
                self._submit(order_reference='UNKNOWN', order_id=False, email=f'guest{i}@example.com')
                for i in range(2)]
            self.assertFalse(fakes[1].acknowledged_at)
            self.assertTrue(self._submit().acknowledged_at)

    def test_limit_per_order(self):
        with patch(f'{MODULE}.MAX_PER_ORDER_DAY', 1):
            self.assertTrue(self._submit(details="First").acknowledged_at)
            self.assertFalse(self._submit(details="Second").acknowledged_at)

    def test_submit_late(self):
        self.order.date_order = fields.Datetime.now() - timedelta(days=60)
        self.assertTrue(self._submit().is_late)

    def test_submit_without_order(self):
        withdrawal = self._submit(order_reference='UNKNOWN', order_id=False)
        self.assertFalse(withdrawal.order_id)
        self.assertFalse(withdrawal.deadline)
        self.assertTrue(withdrawal.activity_ids)
        withdrawal.order_id = self.order
        self.assertTrue(withdrawal.deadline)

    def test_suggested_recipient(self):
        """The chatter must propose the address given by the customer to reply to them."""
        withdrawal = self._submit(
            order_reference='UNKNOWN', order_id=False, email='withdrawal.guest@example.com')
        emails = [
            recipient['email'] for recipient in withdrawal._message_get_suggested_recipients()]
        self.assertIn('withdrawal.guest@example.com', emails)

    def test_statement_survives_errors(self):
        WithdrawalRequest = self.env.registry['myndaris.withdrawal.request']
        with (
            patch.object(WithdrawalRequest, '_get_team_user', side_effect=ValueError("boom")),
            self.assertLogs('odoo.addons.myndaris_withdrawal_button.models.withdrawal_request', 'ERROR'),
        ):
            withdrawal = self._submit()
        self.assertTrue(withdrawal.exists())
        self.assertTrue(withdrawal.acknowledged_at)

    def test_access(self):
        self.order.user_id = self.salesman
        withdrawal = self._submit()
        self.env.flush_all()
        self.assertEqual(withdrawal.with_user(self.salesman).name, withdrawal.name)
        withdrawal.with_user(self.salesman).action_start()
        with self.assertRaises(AccessError):
            withdrawal.with_user(self.other_salesman).check_access('read')
        with self.assertRaises(AccessError):
            withdrawal.with_user(self.public_user).check_access('read')
        with self.assertRaises(AccessError):
            withdrawal.with_user(self.salesman).unlink()

    def test_access_order_without_salesperson(self):
        """Whoever can read the order can read its requests."""
        manager = new_test_user(
            self.env, login='withdrawal_manager', groups='sales_team.group_sale_manager',
            company_id=self.website.company_id.id,
            company_ids=[Command.set(self.website.company_id.ids)])
        self.website.withdrawal_user_id = manager
        self.order.user_id = False
        withdrawal = self._submit()
        unknown = self._submit(order_reference='UNKNOWN', order_id=False)
        self.assertEqual((withdrawal | unknown).user_id, manager)
        self.env.flush_all()
        self.order.with_user(self.salesman).check_access('read')
        withdrawal.with_user(self.salesman).check_access('read')
        action = self.order.with_user(self.salesman).action_view_withdrawal_requests()
        self.assertEqual(action['res_id'], withdrawal.id)
        with self.assertRaises(AccessError):
            unknown.with_user(self.salesman).check_access('read')

        self.order.user_id = self.other_salesman
        self.env.flush_all()
        with self.assertRaises(AccessError):
            withdrawal.with_user(self.salesman).check_access('read')

    def test_settings_user(self):
        """Only someone who will really get the activities can be chosen."""
        internal_user = new_test_user(
            self.env, login='withdrawal_internal', groups='base.group_user',
            company_id=self.website.company_id.id,
            company_ids=[Command.set(self.website.company_id.ids)])
        with self.assertRaises(ValidationError):
            self.website.withdrawal_user_id = internal_user
        other_company = self.env['res.company'].create({'name': "Withdrawal Other Company"})
        other_company_user = new_test_user(
            self.env, login='withdrawal_company', groups='sales_team.group_sale_salesman',
            company_id=other_company.id, company_ids=[Command.set(other_company.ids)])
        with self.assertRaises(ValidationError):
            self.website.withdrawal_user_id = other_company_user
        self.website.withdrawal_user_id = self.other_salesman
        self.website.withdrawal_user_id = False

    def test_settings(self):
        with self.assertRaises(ValidationError):
            self.website.withdrawal_period_days = 0
        with self.assertRaises(ValidationError):
            self.website.withdrawal_margin_days = -1
