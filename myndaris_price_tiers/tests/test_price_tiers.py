from datetime import timedelta

from odoo import fields
from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.myndaris_price_tiers.tests.common import PriceTiersCommon


@tagged('post_install', '-at_install')
class TestPriceTiers(PriceTiersCommon):

    def test_fixed_prices(self):
        self._create_rule(10, price=8.0)
        self._create_rule(50, price=6.0)
        tiers = self._get_tiers()
        self._assert_tiers(tiers, [(1, 9, 10.0), (10, 49, 8.0), (50, None, 6.0)])
        self.assertEqual([tier['saving'] for tier in tiers], [0.0, 20.0, 40.0])
        self.assertEqual([tier['total'] for tier in tiers], [10.0, 80.0, 300.0])
        self._check_with_cart(tiers)

    def test_rules_of_any_scope(self):
        """Rules of the variant, the product, its category and all the products."""
        self._create_rule(5, percent=5, applied_on='3_global', product_tmpl_id=False)
        parent = self.env['product.category'].create({'name': "Stationery"})
        self.product_category.parent_id = parent
        self._create_rule(
            10, percent=10, applied_on='2_product_category', product_tmpl_id=False,
            categ_id=parent.id)
        self._create_rule(20, percent=20)
        self._create_rule(30, percent=30, applied_on='0_product_variant', product_id=self.product.id)
        # Not for this product
        self._create_rule(40, price=1.0, product_tmpl_id=self.service_product.product_tmpl_id.id)
        self._create_rule(
            50, percent=90, applied_on='2_product_category', product_tmpl_id=False,
            categ_id=self.env['product.category'].create({'name': "Food"}).id)

        tiers = self._get_tiers()
        self._assert_tiers(
            tiers, [(1, 4, 10.0), (5, 9, 9.5), (10, 19, 9.0), (20, 29, 8.0), (30, None, 7.0)])
        self._check_with_cart(tiers)

    def test_dates(self):
        now = fields.Datetime.now()
        self._create_rule(5, price=5.0, date_end=now - timedelta(days=1))
        self._create_rule(7, price=4.0, date_start=now + timedelta(days=1))
        self._create_rule(
            10, price=8.0, date_start=now - timedelta(days=1), date_end=now + timedelta(days=1))
        self._assert_tiers(self._get_tiers(), [(1, 9, 10.0), (10, None, 8.0)])

    def test_rules_based_on_other_pricelist(self):
        """The price also changes at the quantities of the pricelists below."""
        base = self._create_pricelist(name="Base")
        other = self._create_pricelist(name="Customers")
        self._create_rule(6, percent=12.5, pricelist_id=base.id)
        self._create_rule(
            24, price=7.0, pricelist_id=base.id, applied_on='0_product_variant',
            product_id=self.product.id)
        self._create_rule(
            0, pricelist_id=other.id, applied_on='3_global', product_tmpl_id=False,
            compute_price='formula', base='pricelist', base_pricelist_id=base.id,
            price_discount=12.5)
        tiers = self._get_tiers(pricelist=other)
        self.assertEqual([tier['min'] for tier in tiers], [1, 6, 24])
        self._check_with_cart(tiers, pricelist=other)

        # Two pricelists cannot send the search of rules round in circles.
        self.env.cr.execute("""
            UPDATE product_pricelist_item
               SET base = 'pricelist', base_pricelist_id = %s
             WHERE pricelist_id = %s
        """, [other.id, base.id])
        self.env.invalidate_all()
        rules = self.template._myndaris_pt_get_rules(self.product, other)
        self.assertEqual(rules.pricelist_id, base + other)

    def test_formula_with_rounding(self):
        self.product.write({'list_price': 9.99, 'standard_price': 3.0})
        self._create_rule(
            10, compute_price='formula', base='list_price', price_discount=15, price_round=0.05)
        self._create_rule(
            25, compute_price='formula', base='standard_price', price_discount=-50,
            price_surcharge=0.99)
        tiers = self._get_tiers()
        self._assert_tiers(tiers, [(1, 9, 9.99), (10, 24, 8.5), (25, None, 5.49)])
        self._check_with_cart(tiers)

    def test_discount_with_many_decimals(self):
        """The cart rounds the discount. In expensive products the difference is some cents."""
        self._enable_discounts()
        self.product.list_price = 1000.0
        base = self._create_pricelist(name="Base")
        self._create_rule(10, percent=12.5, pricelist_id=base.id)
        self._create_rule(
            0, percent=12.5, applied_on='3_global', product_tmpl_id=False, base='pricelist',
            base_pricelist_id=base.id)
        tiers = self._get_tiers()
        self._assert_tiers(tiers, [(1, 9, 875.0), (10, None, 765.6)])
        self.assertEqual(self._add_to_cart(self.product, 10).discount, 23.44)
        self._check_with_cart(tiers)
        self.website.myndaris_pt_in_shop = True
        with self._mock_shop_request():
            prices = self.template._get_sales_prices(self.website)
        self.assertIn("765.60", prices[self.template.id]['myndaris_pt_from'])

        for price_include in (False, True):
            self.product.taxes_id = self._create_tax(21, price_include)
            for selection in ('tax_excluded', 'tax_included'):
                with self.subTest(price_include=price_include, selection=selection):
                    self.website.show_line_subtotals_tax_selection = selection
                    self._check_with_cart(self._get_tiers(), delta=0.01)

    def test_several_rules_with_same_quantity(self):
        self._create_rule(10, percent=10, applied_on='3_global', product_tmpl_id=False)
        self._create_rule(10, price=8.5)
        self._create_rule(10, price=8.0)
        self._create_rule(10, price=7.5, applied_on='0_product_variant', product_id=self.product.id)
        tiers = self._get_tiers()
        self._assert_tiers(tiers, [(1, 9, 10.0), (10, None, 7.5)])
        self._check_with_cart(tiers)

    def test_prices_that_do_not_go_down(self):
        """Equal prices are joined. Quantities with a higher price are left out."""
        self._create_rule(5, price=8.0)
        self._create_rule(10, price=8.0)
        self._create_rule(20, price=9.0)
        self._create_rule(30, price=8.0)
        self._create_rule(40, price=7.0)
        tiers = self._get_tiers()
        self._assert_tiers(tiers, [(1, 4, 10.0), (5, 19, 8.0), (40, None, 7.0)])
        self._check_with_cart(tiers)

    def test_products_without_quantity_prices(self):
        self.assertEqual(self._get_tiers(), [])
        self._create_rule(0, price=9.0)
        self._create_rule(1, price=8.0)
        self._create_rule(10, price=8.5)
        self.assertEqual(self._get_tiers(), [])

    def test_pricelists_turned_off(self):
        """Most shops do not use pricelists: nothing changes in them."""
        self._create_rule(10, price=8.0)
        self.website.myndaris_pt_in_shop = True
        self.env.user.group_ids -= self.group_product_pricelist
        self.assertEqual(self._get_tiers(), [])
        with self._mock_shop_request():
            prices = self.template._get_sales_prices(self.website)
        self.assertNotIn('myndaris_pt_from', prices[self.template.id])

    def test_zero_price(self):
        """Without a price there is nothing to compare, and the shop can hide it."""
        self._create_rule(10, price=8.0)
        rule = self._create_rule(20, price=0.0)
        self._assert_tiers(self._get_tiers(), [(1, 9, 10.0), (10, 19, 8.0)])
        rule.unlink()
        self.product.list_price = 0.0
        for prevent_sale in (False, True):
            self.website.prevent_zero_price_sale = prevent_sale
            self.assertEqual(self._get_tiers(), [])

    def test_hidden(self):
        self._create_rule(10, price=8.0)
        self.assertTrue(self._get_tiers())
        self.template.myndaris_pt_hidden = True
        self.assertFalse(self._get_tiers())
        self.template.myndaris_pt_hidden = False
        self.website.myndaris_pt_enabled = False
        self.assertFalse(self._get_tiers())

    def test_combo(self):
        combo = self.env['product.combo'].create({
            'name': "Test combo",
            'combo_item_ids': [Command.create({'product_id': self.service_product.id})],
        })
        product = self._create_product(
            type='combo', list_price=10.0, combo_ids=[Command.link(combo.id)], taxes_id=False)
        self._create_rule(10, price=8.0, product_tmpl_id=product.product_tmpl_id.id)
        self.assertFalse(self._get_tiers(product))

    def test_saving_is_rounded_down(self):
        self.product.list_price = 3.0
        self._create_rule(10, price=2.0)
        self._create_rule(20, price=1.0)
        self.assertEqual([tier['saving'] for tier in self._get_tiers()], [0.0, 33.3, 66.6])
        # An exact percentage is not lowered.
        self.pricelist.item_ids.unlink()
        self.product.list_price = 9.0
        self._create_rule(30, price=8.55)
        self.assertEqual([tier['saving'] for tier in self._get_tiers()], [0.0, 5.0])

    def test_taxes(self):
        """The totals include the rounding of the taxes, as in the cart."""
        self.product.list_price = 1.99
        self._create_rule(3, price=1.27)
        self._create_rule(7, percent=45.55)
        for price_include in (False, True):
            self.product.taxes_id = self._create_tax(21, price_include)
            for selection in ('tax_excluded', 'tax_included'):
                with self.subTest(price_include=price_include, selection=selection):
                    self.website.show_line_subtotals_tax_selection = selection
                    tiers = self._get_tiers()
                    self.assertEqual([tier['min'] for tier in tiers], [1, 3, 7])
                    # The unit price of the shop has the rounding of the tax of one unit.
                    self._check_with_cart(tiers, delta=0.01)

    def test_fiscal_position(self):
        self.website.show_line_subtotals_tax_selection = 'tax_included'
        fiscal_position = self.env['account.fiscal.position'].create({'name': "Export"})
        tax = self._create_tax(21, price_include=True)
        export_tax = self._create_tax(5)
        export_tax.write({
            'fiscal_position_ids': [Command.set(fiscal_position.ids)],
            'original_tax_ids': [Command.set(tax.ids)],
        })
        self.product.taxes_id = tax
        self._create_rule(10, price=8.0)
        tiers = self._get_tiers(fiscal_position=fiscal_position)
        self.assertAlmostEqual(tiers[1]['price'], 8.0 / 1.21 * 1.05, delta=0.005)
        # The cart rounds the price and its tax separately.
        self._check_with_cart(tiers, fiscal_position=fiscal_position, delta=0.01)

    def test_currency(self):
        currency = self.env['res.currency'].create({
            'name': "TCU",
            'symbol': "T",
            'rounding': 0.01,
            'rate_ids': [Command.create({'rate': 1.37, 'name': '2020-01-01'})],
        })
        pricelist = self._create_pricelist(currency_id=currency.id, selectable=True)
        self._create_rule(10, percent=20, pricelist_id=pricelist.id)
        self._create_rule(50, price=9.0, pricelist_id=pricelist.id)
        tiers = self._get_tiers(pricelist=pricelist)
        self._assert_tiers(tiers, [(1, 9, 13.7), (10, 49, 10.96), (50, None, 9.0)])
        self._check_with_cart(tiers, pricelist=pricelist)

    def test_units_of_measure(self):
        """The quantities of the rules are units, but the visitor can buy packs."""
        self._enable_uom()
        self.template.uom_ids = self.uom_pack_6
        self._create_rule(10, price=8.0)
        self._create_rule(60, price=6.0)
        self._assert_tiers(self._get_tiers(), [(1, 9, 10.0), (10, 59, 8.0), (60, None, 6.0)])
        # Two packs are the first ones that reach 10 units.
        tiers = self._get_tiers(uom=self.uom_pack_6)
        self._assert_tiers(tiers, [(1, 1, 60.0), (2, 9, 48.0), (10, None, 36.0)])
        self._check_with_cart(tiers, uom=self.uom_pack_6)

        # A rule with decimals, for a product sold by weight
        product = self._create_product(
            uom_id=self.uom_kgm.id, list_price=10.0, taxes_id=False)
        self._create_rule(2.5, price=8.0, product_tmpl_id=product.product_tmpl_id.id)
        self._assert_tiers(self._get_tiers(product), [(1, 2, 10.0), (3, None, 8.0)])

    def test_variants(self):
        template = self._create_template_with_sizes(price_extra=2.0)
        small, large = template.product_variant_ids
        self._create_rule(10, percent=10, product_tmpl_id=template.id)
        self._create_rule(
            20, price=7.0, applied_on='0_product_variant', product_tmpl_id=template.id,
            product_id=large.id)
        self._assert_tiers(self._get_tiers(small), [(1, 9, 10.0), (10, None, 9.0)])
        tiers = self._get_tiers(large)
        self._assert_tiers(tiers, [(1, 9, 12.0), (10, 19, 10.8), (20, None, 7.0)])
        self._check_with_cart(tiers, large)

    def test_attributes_without_variants(self):
        template = self._create_template_with_sizes('no_variant', price_extra=2.0)
        self._create_rule(10, percent=10, product_tmpl_id=template.id)
        large = self._get_sizes(template)[1]
        product = template.product_variant_id
        tiers = self._get_tiers(product, combination=large)
        self._assert_tiers(tiers, [(1, 9, 12.0), (10, None, 10.8)])
        self._check_with_cart(tiers, product, combination=large)

    def test_variant_not_created_yet(self):
        """Odoo only creates a dynamic variant when it is bought."""
        template = self._create_template_with_sizes('dynamic', price_extra=2.0)
        self._create_rule(10, percent=10, product_tmpl_id=template.id)
        large = self._get_sizes(template)[1]
        self.assertFalse(template.product_variant_ids)
        tiers = self._get_tiers(template, combination=large)
        self._assert_tiers(tiers, [(1, 9, 12.0), (10, None, 10.8)])
        self._check_with_cart(tiers, template._create_product_variant(large))

    def test_many_tiers(self):
        for number in range(1, 31):
            self._create_rule(number * 10, price=10.0 - number * 0.25)
        tiers = self._get_tiers()
        self.assertEqual(len(tiers), 31)
        self.assertEqual(tiers[-1]['price'], 2.5)

    def test_shop_page(self):
        """The lowest price is calculated by product, and only if the setting is on."""
        self._create_rule(10, price=8.0)
        self._create_rule(50, price=6.0)
        self._create_rule(99, price=7.0)
        other = self._create_product(list_price=5.0, taxes_id=False).product_tmpl_id
        templates = self.template + other

        def get_texts():
            with self._mock_shop_request():
                prices = templates._get_sales_prices(self.website)
            return [prices[template.id].get('myndaris_pt_from') for template in templates]

        self.assertEqual(get_texts(), [None, None])
        self.website.myndaris_pt_in_shop = True
        text, other_text = get_texts()
        self.assertRegex(text, r"^From \D*6\.00\D* \(50\+\)$")
        self.assertFalse(other_text)

        self.template.taxes_id = self._create_tax(10)
        self.website.write({
            'show_line_subtotals_tax_selection': 'tax_included',
            'myndaris_pt_from_text': "Buy {quantity} for {price} each",
        })
        self.assertRegex(get_texts()[0], r"^Buy 50 for \D*6\.60\D* each$")
        self.template.myndaris_pt_hidden = True
        self.assertEqual(get_texts(), [None, None])

    def test_settings(self):
        """Each website has its own settings."""
        other_website = self.env['website'].create({'name': "Other website"})
        self.env['res.config.settings'].create({
            'website_id': self.website.id,
            'myndaris_pt_layout': 'cards',
            'myndaris_pt_message': "Only {quantity} more",
        }).execute()
        self.assertEqual(self.website.myndaris_pt_layout, 'cards')
        self.assertEqual(self.website._myndaris_pt_get_message_text(), "Only {quantity} more")
        self.assertEqual(other_website.myndaris_pt_layout, 'table')

        settings = self.env['res.config.settings'].create({'website_id': self.website.id})
        action = settings.action_myndaris_pt_translate_texts()
        self.assertEqual((action['res_model'], action['res_id']), ('website', self.website.id))
