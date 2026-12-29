from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.myndaris_free_shipping_bar.models.website import (
    DEFAULT_BACKGROUND_COLOR,
    DEFAULT_BAR_COLOR,
    DEFAULT_TEXT_COLOR,
    get_contrast_ratio,
)
from odoo.addons.myndaris_free_shipping_bar.tests.common import FreeShippingBarCommon
from odoo.addons.payment.tests.common import PaymentCommon


@tagged('post_install', '-at_install')
class TestFreeShippingBar(FreeShippingBarCommon):

    # === AMOUNT === #

    def test_missing_amount(self):
        bar = self._get_bar()
        self.assertFalse(bar['reached'])
        self.assertEqual(bar['missing'], 80.0)
        self.assertEqual(bar['percent'], 20)
        self.assertFalse(bar['note'])
        self.assertEqual(self._get_text(), "Add $ 80.00 more to get free shipping.")

    def test_same_limit_as_odoo(self):
        """The bar and the delivery price change with the same amount."""
        for price, reached in ((99.99, False), (100.0, True), (100.01, True)):
            self.order.order_line.price_unit = price
            self.assertEqual(self._get_bar()['reached'], reached, price)
            rate = self.carrier.rate_shipment(self.order)
            self.assertEqual(rate['price'] == 0.0, reached, price)
        self.assertEqual(self._get_text(), "Your order gets free shipping.")
        self.order.order_line.price_unit = 99.99
        self.assertEqual(self._get_bar()['missing'], 0.01)
        self.assertEqual(self._get_bar()['percent'], 99)

    def test_taxes_and_discounts_count(self):
        company = self.website.company_id
        tax = self.env['account.tax'].create({
            'name': "Test 10%",
            'amount': 10.0,
            'price_include_override': 'tax_excluded',
            'company_id': company.id,
            'tax_group_id': self.env['account.tax.group'].create({
                'name': "Test tax group",
                'company_id': company.id,
            }).id,
        })
        self.order.order_line.tax_ids = [Command.set(tax.ids)]
        self.assertAlmostEqual(self._get_bar()['missing'], 78.0)
        self.order.order_line.discount = 50.0
        self.assertAlmostEqual(self._get_bar()['missing'], 89.0)

    def test_delivery_does_not_count(self):
        self.order.set_delivery_line(self.carrier, 5.0)
        self.assertAlmostEqual(self.order.amount_total, 25.0)
        self.assertAlmostEqual(self._get_bar()['missing'], 80.0)

    def test_other_currency(self):
        """The limit is in the currency of the company and the text in that of the order."""
        currency = self.setup_other_currency('EUR', rates=[('2020-01-01', 0.5)])
        pricelist = self._create_pricelist(currency_id=currency.id, website_id=self.website.id)
        order = self._create_order(pricelist_id=pricelist.id)
        order.order_line.price_unit = 20.0  # 40 in the currency of the company
        bar = self._get_bar(order)
        self.assertAlmostEqual(bar['missing'], 30.0)
        self.assertEqual(bar['percent'], 40)

    def test_shop_on_holiday(self):
        """The bar does not ask for more products while `myndaris_shop_vacation` pauses the shop."""
        if 'myndaris_vacation_enabled' not in self.website._fields:
            self.skipTest("myndaris_shop_vacation is not installed")
        today = fields.Date.today()
        self.website.write({
            'myndaris_vacation_enabled': True,
            'myndaris_vacation_mode': 'closed',
            'myndaris_vacation_start': today - timedelta(days=2),
            'myndaris_vacation_end': today + timedelta(days=2),
        })
        self.assertFalse(self._get_bar())
        self.website.myndaris_vacation_mode = 'delayed'
        self.assertTrue(self._get_bar())

    # === DELIVERY METHODS === #

    def test_methods_without_free_amount(self):
        self.carrier.free_over = False
        self.assertFalse(self._get_bar())
        self.assertFalse(self.website._myndaris_fsb_has_threshold())
        self.carrier.write({'free_over': True, 'website_published': False})
        self.assertFalse(self._get_bar())
        self.assertFalse(self.website._myndaris_fsb_has_threshold())
        self.carrier.website_published = True
        self.assertTrue(self._get_bar())
        self.assertTrue(self.website._myndaris_fsb_has_threshold())

    def test_method_that_is_always_free(self):
        self.carrier.fixed_price = 0.0
        self.assertFalse(self._get_bar())
        self.assertFalse(
            self.website._myndaris_fsb_has_threshold(), "The settings warn that it is hidden.")

    def test_method_based_on_rules(self):
        """Odoo ignores the free amount of the methods based on rules."""
        self.carrier.write({
            'delivery_type': 'base_on_rule',
            'price_rule_ids': [Command.create({
                'variable': 'price', 'operator': '>=', 'max_value': 0, 'list_base_price': 5,
            })],
        })
        self.assertFalse(self._get_bar())

    def test_closest_method_is_named(self):
        self._create_carrier(name="Express", free_over=True, amount=50.0)
        self.assertEqual(
            self._get_text(), "Add $ 30.00 more to get free shipping with Express.")
        self.order.order_line.price_unit = 60.0
        self.assertEqual(self._get_text(), "Your order gets free shipping with Express.")

    def test_method_of_another_website(self):
        other_website = self.env['website'].create({'name': "Other website"})
        self.carrier.website_id = other_website
        self.assertFalse(self._get_bar())
        self.assertFalse(self.website._myndaris_fsb_has_threshold())

    def test_services_are_not_delivered(self):
        self.order.order_line = [
            Command.clear(),
            Command.create({'product_id': self.service_product.id}),
        ]
        self.assertFalse(self._get_bar())

    # === ADDRESS === #

    def test_country_of_the_customer(self):
        self.carrier.country_ids = self.country_es
        bar = self._get_bar()
        self.assertTrue(bar)
        self.assertFalse(bar['note'], "The address is known.")
        self.partner.country_id = self.country_fr
        self.assertFalse(self._get_bar())

    def test_visitor_without_address(self):
        order = self._create_order(partner_id=self.public_partner.id)
        self.website.company_id.country_id = self.country_es
        bar = self._get_bar(order)
        self.assertTrue(bar)
        self.assertFalse(bar['note'], "The method does not depend on the address.")

        self.carrier.country_ids = self.country_es
        self.assertTrue(self._get_bar(order)['note'])
        self.carrier.country_ids = self.country_fr
        self.assertFalse(self._get_bar(order))

        self.carrier.country_ids = False
        self.website.myndaris_fsb_without_address = False
        self.assertFalse(self._get_bar(order))
        self.assertTrue(self._get_bar(), "Customers with an address still see it.")

    # === SETTINGS === #

    def test_disabled(self):
        self.website.myndaris_fsb_enabled = False
        self.assertFalse(self._get_bar())

    def test_own_texts(self):
        self.website.write({
            'myndaris_fsb_text_missing': "Only {amount} left for {method} {other}",
            'myndaris_fsb_text_reached': "Done: {method}",
        })
        self.carrier.name = "{amount}"
        self.assertEqual(self._get_text(), "Only $ 80.00 left for {amount} {other}")
        self.order.order_line.price_unit = 100.0
        self.assertEqual(self._get_text(), "Done: {amount}")

    def test_text_needs_the_amount(self):
        with self.assertRaises(ValidationError):
            self.website.myndaris_fsb_text_missing = "Almost there"

    def test_translations_need_the_amount(self):
        """The translation dialog can change other languages than the one of the user."""
        self.env['res.lang']._activate_lang('fr_FR')
        self.website.myndaris_fsb_text_missing = "Only {amount} left"
        with self.assertRaises(ValidationError):
            self.website.update_field_translations(
                'myndaris_fsb_text_missing', {'fr_FR': "Plus que {montant}"})
        self.website.update_field_translations(
            'myndaris_fsb_text_missing', {'fr_FR': "Plus que {amount}"})
        self.assertEqual(self.website.myndaris_fsb_text_missing, "Only {amount} left")
        self.assertEqual(
            self.website.with_context(lang='fr_FR').myndaris_fsb_text_missing, "Plus que {amount}")

    def test_text_without_the_amount_is_not_shown(self):
        # A new record is not validated, like a text that did not come from the settings.
        website = self.env['website'].new({'myndaris_fsb_text_missing': "Almost there"})
        text = website._myndaris_fsb_get_text(
            {'reached': False, 'missing': 80.0}, self.order.currency_id, "Standard")
        self.assertIn("more to get free shipping.", text)

    def test_colors(self):
        with self.assertRaises(ValidationError):
            self.website.myndaris_fsb_bar_color = "red; position: fixed"
        self.website.myndaris_fsb_bar_color = '#00AA00'
        self.assertEqual(self._get_bar()['bar_color'], '#00AA00')

    def test_contrast(self):
        self.assertAlmostEqual(get_contrast_ratio('#000000', '#FFFFFF'), 21.0)
        self.assertGreater(get_contrast_ratio(DEFAULT_BACKGROUND_COLOR, DEFAULT_TEXT_COLOR), 4.5)
        self.assertGreater(get_contrast_ratio(DEFAULT_BACKGROUND_COLOR, DEFAULT_BAR_COLOR), 3.0)
        settings = self.env['res.config.settings'].create({'website_id': self.website.id})
        self.assertFalse(settings.myndaris_fsb_low_contrast)
        settings.myndaris_fsb_text_color = '#FFFFFF'
        self.assertTrue(settings.myndaris_fsb_low_contrast)


@tagged('post_install', '-at_install')
class TestFreeShippingBarPartialPayment(FreeShippingBarCommon, PaymentCommon):

    def test_partially_paid_cart(self):
        """The bar does not ask for more products when Odoo refuses any change to the cart."""
        self.assertTrue(self._get_bar())
        self._create_transaction(
            flow='direct',
            amount=self.order.amount_total / 2,
            currency_id=self.order.currency_id.id,
            sale_order_ids=[self.order.id],
            state='done',
        )
        self.assertTrue(self.order._is_partially_paid())
        self.assertFalse(self._get_bar())
