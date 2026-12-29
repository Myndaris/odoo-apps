from odoo.tests import HttpCase, tagged

from odoo.addons.myndaris_lowest_price.tests.common import LowestPriceCommon


@tagged('post_install', '-at_install')
class TestLowestPriceHttp(LowestPriceCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product.name = "Lowest price lamp"
        cls._let_days_pass(40)
        cls._create_discount(20)
        cls.text = "Lowest price in the 30 days before the reduction:"

    def test_product_page(self):
        response = self.url_open(self.product.product_tmpl_id.website_url)
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.text, response.text)

    def test_shop_page(self):
        response = self.url_open('/shop?search=Lowest price lamp')
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.text, response.text)

    def test_combination_info(self):
        info = self.make_jsonrpc_request('/website_sale/get_combination_info', {
            'product_template_id': self.product.product_tmpl_id.id,
            'product_id': self.product.id,
            'combination': [],
            'add_qty': 1,
        })
        self.assertIn(self.text, info['myndaris_lowest_price'])
