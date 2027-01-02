import json
from datetime import timedelta

from odoo import fields
from odoo.fields import Command
from odoo.tests import HttpCase, tagged

from odoo.addons.myndaris_dispatch_timer.tests.common import DispatchCommon

URL = '/myndaris_dispatch_timer/message'


@tagged('post_install', '-at_install')
class TestDispatchHttp(DispatchCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_always_before_cutoff()

    def _open_product(self):
        response = self.url_open(self.template.website_url, timeout=60)
        self.assertEqual(response.status_code, 200)
        return response.text

    def _add_to_cart(self):
        self.make_jsonrpc_request('/shop/cart/add', {
            'product_template_id': self.template.id,
            'product_id': self.template.product_variant_id.id,
            'quantity': 1,
        }, timeout=60)

    def test_product_page(self):
        page = self._open_product()
        self.assertEqual(page.count('o_myndaris_dt_slot'), 1)
        self.assertIn('o_myndaris_dt_at_after_cart', page)
        self.assertIn('data-dt-expiry', page)
        self.assertIn("and it ships today.", page)
        self.timetable.position = 'before_cart'
        self.assertIn('o_myndaris_dt_at_before_cart', self._open_product())
        self.timetable.on_product_page = False
        self.assertNotIn('o_myndaris_dt', self._open_product())
        self.timetable.write({'on_product_page': True, 'published': False})
        self.assertNotIn('o_myndaris_dt', self._open_product())

    def test_message_route(self):
        values = {'product_template_id': str(self.template.id)}
        self.assertIn("and it ships today.", self.make_jsonrpc_request(URL, values, timeout=60))
        for wrong_id in ('abc', -1, 2**40, 0.5, [1]):
            with self.subTest(wrong_id=wrong_id):
                self.assertEqual(
                    self.make_jsonrpc_request(URL, {'product_template_id': wrong_id}, timeout=60), '')
        self.assertEqual(self.make_jsonrpc_request(URL, {}, timeout=60), '', "There is no cart")
        self.template.website_published = False
        self.assertEqual(
            self.make_jsonrpc_request(URL, values, timeout=60), '', "It is not public")

    def test_change_of_variant(self):
        attribute = self.env['product.attribute'].create({
            'name': "Size", 'value_ids': [Command.create({'name': "S"}), Command.create({'name': "L"})]})
        self.template.attribute_line_ids = [Command.create({
            'attribute_id': attribute.id, 'value_ids': [Command.set(attribute.value_ids.ids)]})]
        variant = self.template.product_variant_ids[1]
        values = {
            'product_template_id': self.template.id,
            'product_id': variant.id,
            'combination': variant.product_template_attribute_value_ids.ids,
            'add_qty': 1,
        }
        info = self.make_jsonrpc_request('/website_sale/get_combination_info', values, timeout=60)
        self.assertNotIn('myndaris_dispatch', info)
        info = self.make_jsonrpc_request(
            '/website_sale/get_combination_info', {**values, 'myndaris_dispatch': True}, timeout=60)
        self.assertIn(f'data-dt-product="{variant.id}"', info['myndaris_dispatch'])

    def test_cart(self):
        self._add_to_cart()
        page = self.url_open('/shop/cart', timeout=60).text
        self.assertEqual(page.count('o_myndaris_dt_slot'), 1)
        self.assertIn("and it ships today.", page)
        self.assertIn("and it ships today.", self.make_jsonrpc_request(URL, {}, timeout=60))
        self.timetable.in_cart = False
        self.assertNotIn('o_myndaris_dt_slot', self.url_open('/shop/cart', timeout=60).text)

    def test_customer_portal(self):
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'website_id': self.website.id,
            'order_line': [Command.create({'product_id': self.template.product_variant_id.id})],
        })
        order.action_confirm()
        page = self.url_open(order.get_portal_url(), timeout=60).text
        self.assertIn("Estimated dispatch", page)
        self.assertIn("not a guaranteed delivery date", page)
        order.commitment_date = fields.Datetime.now() + timedelta(days=60)
        self.assertNotIn(
            "Estimated dispatch", self.url_open(order.get_portal_url(), timeout=60).text)

    def test_units_are_valid_json(self):
        from lxml import html
        page = html.fromstring(self._open_product())
        [message] = page.xpath("//div[@data-dt-units]")
        self.assertEqual(json.loads(message.get('data-dt-units'))[0], [86400, "d"])
