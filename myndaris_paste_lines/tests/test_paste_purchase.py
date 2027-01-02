from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PasteLinesCase


@tagged('post_install', '-at_install')
class TestPastePurchase(PasteLinesCase):

    def setUp(self):
        super().setUp()
        self.table.seller_ids = [
            Command.create({'partner_id': self.partner.id, 'product_code': 'V-77', 'price': 80, 'min_qty': 1}),
            Command.create({'partner_id': self.partner.id, 'product_code': 'V-77', 'price': 70, 'min_qty': 50}),
        ]
        self.order = self.env['purchase.order'].with_user(self.buyer).create({'partner_id': self.partner.id})

    def test_vendor_codes_and_prices(self):
        text = 'Ref\tQty\nV-77\t2\nv-77\t50\n00123\t3'
        results = self.check(self.order, text)
        self.assertEqual([result['product']['id'] for result in results], [self.table.id, self.table.id, self.chair.id])
        self.assertEqual([result['unit_price'] for result in results], [80, 70, 20])
        lines = self.paste(self.order, text)
        self.assertEqual(lines.mapped('price_unit'), [80, 70, 20])
        self.assertEqual(lines.mapped('product_qty'), [2, 50, 3])
        self.assertTrue(all(lines.mapped('date_planned')))
        self.assertAlmostEqual(sum(result['subtotal'] for result in results), self.order.amount_untaxed)

    def test_code_of_another_vendor(self):
        order = self.order.copy({'partner_id': self.env['res.partner'].create({'name': "Another vendor"}).id})
        self.assertEqual(self.check(order, 'Ref\tQty\nV-77\t2')[0]['state'], 'problem')

    def test_vendor_code_with_other_capital_letters(self):
        self.table.seller_ids.product_code = 'Vx-7'
        for code in ('VX-7', 'vx-7', 'Vx-7'):
            self.assertEqual(self.check(self.order, f'Ref\tQty\n{code}\t2')[0]['product']['id'], self.table.id)

    def test_same_code_for_two_products(self):
        self.lamp.default_code = 'V-77'
        result = self.check(self.order, 'Ref\tQty\nV-77\t2')[0]
        self.assertEqual({candidate['id'] for candidate in result['candidates']}, {self.table.id, self.lamp.id})

    def test_prices_of_the_list(self):
        line = self.paste(self.order, 'Ref\tQty\tPrice\tDiscount\nV-77\t2\t75,50\t10', use_prices=True)
        self.assertEqual((line.price_unit, line.discount, line.price_subtotal), (75.5, 10, 135.9))

    def test_sections_and_undo(self):
        lines = self.paste(self.order, 'Ref\tQty\nFor the lobby\t\nV-77\t2')
        self.assertEqual(lines.mapped('display_type'), ['line_section', False])
        self.assertEqual(self.undo(self.order), 2)
        self.assertFalse(self.order.order_line)

    def test_products_not_for_purchase(self):
        self.lamp.purchase_ok = False
        self.assertIn("not for purchase", self.check(self.order, 'Name\tQty\nFloor lamp\t2')[0]['messages'][0]['text'])

    def test_copied_lines_can_be_pasted_back(self):
        lines = self.paste(self.order, 'Ref\tQty\tPrice\tNotes\nV-77\t2\t75,50\tUrgent\n00123\t1\t20\t', use_prices=True)
        self.assertTrue(lines[0].name.endswith("Urgent"))
        copied = self.order.myndaris_paste_copy()
        other = self.order.copy({'order_line': False})
        new_lines = self.paste(other, '\n'.join('\t'.join(row) for row in [copied['header'], *copied['rows']]), use_prices=True)
        for name in ('name', 'product_qty', 'price_unit'):
            self.assertEqual(new_lines.mapped(name), lines.mapped(name))

    def test_confirmed_orders(self):
        rows, options = self.read_rows(self.order, 'Ref\tQty\nV-77\t2')
        self.order.myndaris_paste_add(rows, options)
        self.order.button_confirm()
        with self.assertRaises(UserError):
            self.order.myndaris_paste_add(rows, options)
        with self.assertRaises(UserError):
            self.undo(self.order)
