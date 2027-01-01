from odoo.tests import tagged

from odoo.addons.myndaris_price_tiers.tests.common import PriceTiersCommon


@tagged('post_install', '-at_install')
class TestPriceTiersCart(PriceTiersCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website.myndaris_pt_in_cart = True
        cls._create_rule(10, price=8.0)
        cls._create_rule(50, price=6.0)

    def _get_message(self, line, pricelist=None):
        with self._mock_shop_request(pricelist, cart=line.order_id) as request:
            return request.cart.order_line._myndaris_pt_get_cart_message()

    def test_next_price(self):
        line = self._add_to_cart(self.product, 7)
        self.assertRegex(self._get_message(line), r"^Add 3 more and pay \D*8\.00\D* each\.$")
        line.product_uom_qty = 48
        self.assertRegex(self._get_message(line), r"^Add 2 more and pay \D*6\.00\D* each\.$")
        line.product_uom_qty = 50
        self.assertFalse(self._get_message(line))

    def test_unusual_quantities(self):
        """A seller can write any quantity in the cart of a customer."""
        line = self._add_to_cart(self.product, 7)
        line.product_uom_qty = 7.5
        self.assertRegex(self._get_message(line), r"^Add 3 more and pay \D*8\.00\D* each\.$")
        line.product_uom_qty = 0
        self.assertFalse(self._get_message(line))

    def test_own_text(self):
        self.website.myndaris_pt_message = "{price} from {quantity} more, {name} 100%"
        line = self._add_to_cart(self.product, 9)
        self.assertRegex(self._get_message(line), r"8\.00\D* from 1 more, {name} 100%$")

    def test_no_message(self):
        line = self._add_to_cart(self.product, 7)
        self.website.myndaris_pt_in_cart = False
        self.assertFalse(self._get_message(line))
        self.website.myndaris_pt_in_cart = True
        self.template.myndaris_pt_hidden = True
        self.assertFalse(self._get_message(line))

    def test_line_with_its_own_price(self):
        """A price that does not follow the pricelist may not change with the quantity."""
        line = self._add_to_cart(self.product, 7)
        line.price_unit = 9.0
        self.assertFalse(self._get_message(line))
        line.write({'price_unit': 10.0, 'discount': 50.0})
        self.assertFalse(self._get_message(line))

    def test_discount_line(self):
        """The cart can show the price before the discount: it is still the one of the pricelist."""
        self._enable_discounts()
        self.pricelist.item_ids.unlink()
        self._create_rule(5, percent=33.33)
        self._create_rule(20, percent=50)
        line = self._add_to_cart(self.product, 6)
        self.assertEqual(line.discount, 33.33)
        self.assertRegex(self._get_message(line), r"^Add 14 more and pay \D*5\.00\D* each\.$")
