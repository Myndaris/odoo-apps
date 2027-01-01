from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged

from .common import QuickOrderCase


@tagged('post_install', '-at_install')
class TestQuickOrderCart(QuickOrderCase):

    def test_add_to_the_cart(self):
        self.sign_in(self.anna)
        answer = self.add(('DESK-01', 2), ('NOTHING', 1), ('LAMP-22', 3), ('DESK-01', 1))
        self.assertEqual([line['status'] for line in answer['lines']], ['added', 'not_found', 'added'])
        self.assertEqual((answer['added'], answer['cart_quantity']), (2, 6))
        cart = self.get_cart(self.anna)
        self.assertEqual(
            {line.product_id: line.product_uom_qty for line in cart.order_line}, {self.desk: 3, self.lamp: 3})
        # The same products go to the same lines of the cart.
        self.assertEqual(self.add(('DESK-01', 4), ('CHAIR-5', 1))['cart_quantity'], 11)
        self.assertEqual(self.get_cart(self.anna), cart)
        self.assertEqual(len(cart.order_line), 3)
        self.assertEqual(cart.order_line.filtered(lambda line: line.product_id == self.desk).product_uom_qty, 7)

    def test_nothing_to_add_does_not_create_a_cart(self):
        self.sign_in(self.anna)
        self.assertFalse(self.add(('NOTHING', 1))['added'])
        self.assertFalse(self.get_cart(self.anna))

    def test_the_server_decides_the_price(self):
        lines = [{'product_id': self.desk.id, 'quantity': 1, 'price': 1, 'amount': 1, 'price_unit': 1}]
        self.assertEqual(self.ask('add', lines=lines)['added'], 1)
        self.assertEqual(self.get_cart().amount_untaxed, 100)

    def test_product_that_disappears(self):
        self.assertEqual({line['status'] for line in self.check((self.desk, 1), (self.lamp, 1))}, {'ok'})
        self.desk.is_published = False
        answer = self.add((self.desk, 1), (self.lamp, 1))
        self.assertEqual([line['status'] for line in answer['lines']], ['not_found', 'added'])
        self.assertEqual(self.get_cart().order_line.product_id, self.lamp)

    def test_a_refused_product_does_not_stop_the_others(self):
        SaleOrder = self.registry['sale.order']
        original = SaleOrder._prepare_order_line_values

        def prepare(order, product_id, *args, **kwargs):
            if product_id == self.desk.id:
                raise UserError("Not this one")
            return original(order, product_id, *args, **kwargs)

        with patch.object(SaleOrder, '_prepare_order_line_values', prepare):
            answer = self.add(('DESK-01', 1), ('LAMP-22', 1), ('CHAIR-5', 1))
        self.assertEqual([line['status'] for line in answer['lines']], ['unavailable', 'added', 'added'])
        self.assertEqual(self.get_cart().order_line.product_id, self.lamp | self.chair)

    def test_many_lines(self):
        products = self.env['product.template'].create([{
            'name': f"Part {index}", 'default_code': f'PART-{index}', 'list_price': index + 0.37,
            'is_published': True, 'taxes_id': [Command.clear()],
        } for index in range(120)]).product_variant_id
        lines = [(f'part-{index}', index % 7 + 1) for index in range(120)]
        total = sum(line['amount'] for line in self.check(*lines))
        self.assertEqual(self.add(*lines)['added'], 120)
        cart = self.get_cart()
        self.assertEqual(cart.order_line.product_id, products)
        self.assertAlmostEqual(cart.amount_total, total)

    def test_the_totals_are_those_of_the_cart(self):
        """ Discounts by quantity, prices with many decimals and taxes, in both ways of showing them. """
        self.enable('product.group_product_pricelist', 'sale.group_discount_per_so_line')
        tax = self.env['account.tax'].create({'name': "Tax 21", 'amount': 21, 'company_id': self.website.company_id.id})
        self.lamp.write({'list_price': 1.005, 'taxes_id': [Command.set(tax.ids)]})
        self.desk.taxes_id = tax
        pricelist = self.env['product.pricelist'].create({
            'name': "Wholesale", 'currency_id': self.website.currency_id.id, 'website_id': self.website.id,
            'selectable': True, 'item_ids': [
                Command.create({
                    'compute_price': 'discount', 'price_discount': 12.5, 'min_quantity': 10}),
                Command.create({
                    'compute_price': 'fixed', 'fixed_price': 41.99, 'min_quantity': 0,
                    'product_tmpl_id': self.chair.product_tmpl_id.id})]})
        self.company.property_product_pricelist = pricelist
        (self.anna.partner_id | self.ben.partner_id).property_product_pricelist = pricelist
        lines = [('DESK-01', 12), ('LAMP-22', 7), ('CHAIR-5', 3)]
        for show, user in (('tax_included', self.anna), ('tax_excluded', self.ben)):
            with self.subTest(show=show):
                pricelist.tax_display = show
                self.sign_in(user)
                desk, lamp, chair = self.check(*lines)
                self.assertTrue(desk['list_price_text'])
                self.assertEqual(chair['amount'], 125.97)
                self.add(*lines)
                cart = self.get_cart(user)
                self.assertEqual(cart.pricelist_id, pricelist)
                self.assertEqual(
                    cart.order_line.mapped('price_total' if show == 'tax_included' else 'price_subtotal'),
                    [line['amount'] for line in (desk, lamp, chair)])

    def test_free_products_are_not_sold_if_the_shop_forbids_it(self):
        gift = self._create_product("Sample", 'FREE', 0)
        self.assertEqual(self.check((gift, 1))[0]['status'], 'ok')
        self.website.write({'prevent_sale': True, 'prevent_sale_for': 'zero_price'})
        self.assertEqual(self.check((gift, 1))[0]['status'], 'unavailable')
        self.assertEqual(self.add((gift, 1), ('LAMP-22', 1))['added'], 1)

    def test_categories_that_are_not_sold_online(self):
        category = self.env['product.public.category'].create({'name': "Only in the shop"})
        self.desk.public_categ_ids = category
        self.website.write({
            'prevent_sale': True, 'prevent_sale_for': 'specific_categories',
            'prevent_sale_for_categories': category.ids})
        self.assertEqual([line['status'] for line in self.check(('DESK-01', 1), ('LAMP-22', 1))], ['unavailable', 'ok'])
        self.assertEqual(self.add(('DESK-01', 1), ('LAMP-22', 1))['added'], 1)
        self.assertEqual(self.get_cart().order_line.product_id, self.lamp)

    def test_minimum_quantity(self):
        self.desk.minimum_quantity = 6
        line = self.check(('DESK-01', 2))[0]
        self.assertEqual((line['status'], line['quantity'], len(line['notes'])), ('ok', 6, 1))
        self.assertEqual(self.add(('DESK-01', 2))['cart_quantity'], 6)
        # With them already in the cart, there is no minimum for the rest.
        self.assertEqual(self.check(('DESK-01', 2))[0]['quantity'], 2)
