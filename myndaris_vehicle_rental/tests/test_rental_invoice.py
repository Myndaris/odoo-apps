from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged

from .common import RentalMixin


@tagged('post_install', '-at_install')
class TestRentalInvoice(RentalMixin, AccountTestInvoicingCommon):

    @classmethod
    def get_default_groups(cls):
        return super().get_default_groups() \
            | cls.env.ref('myndaris_vehicle_rental.group_manager') \
            | cls.env.ref('myndaris_vehicle_rental.group_identity') \
            | cls.env.ref('product.group_product_manager')

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._prepare_rental()
        cls.product = cls.env['product.product'].create({
            'name': "Test Rental", 'type': 'service',
            'taxes_id': [Command.set(cls.company_data['default_tax_sale'].ids)]})
        cls.rate.product_id = cls.product
        cls.extra.product_id = cls.product

    def test_invoice_in_two_parts(self):
        booking = self._create_booking(extra_ids=[Command.create({
            'kind': 'extra', 'extra_id': self.extra.id})])
        with self.assertRaises(UserError):
            booking.action_create_invoice()
        booking.action_book()
        self.assertTrue(booking.to_invoice)
        booking.action_create_invoice()
        invoice = booking.invoice_ids
        self.assertEqual(invoice.move_type, 'out_invoice')
        self.assertEqual(invoice.partner_id, self.partner)
        self.assertEqual(invoice.amount_untaxed, 165)
        self.assertAlmostEqual(invoice.amount_total, booking.amount_total)
        self.assertGreater(booking.amount_tax, 0)
        self.assertFalse(booking.to_invoice)
        with self.assertRaises(UserError):
            booking.action_create_invoice()

        self._hand_over(booking)
        self._bring_back(booking, fuel='7')
        self.assertTrue(booking.to_invoice)
        booking.action_create_invoice()
        self.assertEqual(booking.invoice_count, 2)
        self.assertEqual((booking.invoice_ids - invoice).amount_untaxed, 12)
        with self.assertRaises(UserError):
            booking.action_update_return_charges()

    def test_cancelled_invoice_can_be_made_again(self):
        booking = self._create_booking()
        booking.action_book()
        booking.action_create_invoice()
        with self.assertRaises(UserError):
            booking.action_cancel()
        booking.rental_invoice_id.button_cancel()
        self.assertTrue(booking.to_invoice)
        self.assertFalse(booking.is_rental_invoiced)
        booking.action_cancel()
        self.assertEqual(booking.state, 'cancelled')
