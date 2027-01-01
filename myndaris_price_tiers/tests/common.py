from odoo.fields import Command

from odoo.addons.website.tools import MockRequest
from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


class PriceTiersCommon(WebsiteSaleCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website.show_line_subtotals_tax_selection = 'tax_excluded'
        cls.website.sequence = -1
        cls.template = cls.product.product_tmpl_id
        cls.product.write({
            'name': "Test notebook",
            'list_price': 10.0,
            'taxes_id': [Command.clear()],
        })

    @classmethod
    def _create_rule(cls, min_quantity, price=None, percent=None, **values):
        """Create a rule with a fixed price or a percentage, by default for the test product."""
        if price is not None:
            values.update({'compute_price': 'fixed', 'fixed_price': price})
        elif percent is not None:
            values.update({'compute_price': 'percentage', 'percent_price': percent})
        return cls.env['product.pricelist.item'].create({
            'pricelist_id': cls.pricelist.id,
            'applied_on': '1_product',
            'product_tmpl_id': cls.template.id,
            'min_quantity': min_quantity,
            **values,
        })

    @classmethod
    def _enable_discounts(cls):
        """Show the discounts on the order lines, as in the settings of Sales."""
        cls.env.ref('base.group_user').implied_ids += cls.env.ref(
            'sale.group_discount_per_so_line')

    @classmethod
    def _create_template_with_sizes(cls, create_variant='always', price_extra=0.0):
        """Return a published product with two sizes; the second one can be more expensive."""
        attribute = cls.env['product.attribute'].create({
            'name': "Test size",
            'create_variant': create_variant,
            'value_ids': [Command.create({'name': "S"}), Command.create({'name': "L"})],
        })
        template = cls.env['product.template'].create({
            'name': "Shirt",
            'list_price': 10.0,
            'taxes_id': [Command.clear()],
            'website_published': True,
            'attribute_line_ids': [Command.create({
                'attribute_id': attribute.id,
                'value_ids': [Command.set(attribute.value_ids.ids)],
            })],
        })
        cls._get_sizes(template)[1].price_extra = price_extra
        return template

    @classmethod
    def _get_sizes(cls, template):
        return template.attribute_line_ids.product_template_value_ids

    @classmethod
    def _create_tax(cls, amount, price_include=False):
        return cls.env['account.tax'].create({
            'name': f"Test {amount} {price_include}",
            'amount': amount,
            'price_include_override': 'tax_included' if price_include else 'tax_excluded',
        })

    def _mock_shop_request(self, pricelist=None, fiscal_position=None, cart=None):
        """The shop takes the pricelist and the cart from the session of the visitor."""
        self.env.user.partner_id.property_account_position_id = fiscal_position
        # They are calculated only once in each request.
        self.website.invalidate_recordset(['pricelist_id', 'currency_id', 'fiscal_position_id'])
        return MockRequest(
            self.env, website=self.website,
            website_sale_current_pl=(pricelist or self.pricelist).id,
            sale_order_id=cart.id if cart else None)

    def _get_tiers(
        self, product=None, combination=None, pricelist=None, fiscal_position=None,
    ):
        """Return the quantity prices of a variant, or of a template without variants yet."""
        product = product or self.product
        template = product if product._name == 'product.template' else product.product_tmpl_id
        combination = combination or self.env['product.template.attribute.value']
        with self._mock_shop_request(pricelist, fiscal_position):
            return template._myndaris_pt_get_tiers(
                product.with_context(**product._get_product_price_context(combination)),
                with_total=True)

    def _add_to_cart(
        self, product, quantity, combination=None, pricelist=None, fiscal_position=None,
    ):
        """Return the line of a new cart, filled in the same way as by the visitors."""
        pricelist = pricelist or self.pricelist
        order = self._create_so(
            order_line=[], pricelist_id=pricelist.id,
            fiscal_position_id=fiscal_position.id if fiscal_position else False)
        with self._mock_shop_request(pricelist, fiscal_position, order):
            order._cart_update(
                product.id, add_qty=quantity,
                no_variant_attribute_value_ids=combination.ids if combination else [])
        self.assertEqual(order.pricelist_id, pricelist)
        self.assertEqual(order.order_line.product_uom_qty, quantity)
        return order.order_line

    def _check_with_cart(self, tiers, product=None, delta=0.005, **kwargs):
        """Compare each price with the one of a real cart, at both ends of its quantities.

        :param float delta: half a cent, the rounding of the unit prices of the shop
        """
        self.assertGreater(len(tiers), 1)
        for tier in tiers:
            for quantity in {tier['min'], tier['max'] or tier['min'] + 7}:
                line = self._add_to_cart(product or self.product, quantity, **kwargs)
                amount = line._get_cart_display_price()
                with self.subTest(quantity=quantity):
                    self.assertAlmostEqual(tier['price'], amount / quantity, delta=delta + 1e-6)
                    if quantity == tier['min']:
                        self.assertAlmostEqual(tier['total'], amount, places=6)

    def _assert_tiers(self, tiers, expected):
        """Check the minimum, the maximum and the price of each tier."""
        self.assertEqual(
            [(tier['min'], tier['max'], round(tier['price'], 2)) for tier in tiers], expected)
