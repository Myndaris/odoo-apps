from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged
from odoo.tools.misc import format_amount

from odoo.addons.base.tests.test_ir_cron import CronMixinCase
from odoo.addons.myndaris_lowest_price.tests.common import LowestPriceCommon


@tagged('post_install', '-at_install')
class TestPriceHistory(LowestPriceCommon, CronMixinCase):

    def test_first_price_is_recorded_when_published(self):
        product = self._create_product(website_published=False, list_price=50.0)
        self.assertFalse(self._get_entries(product))

        product.website_published = True
        entry = self._get_entries(product)
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry.price, 50.0)
        self.assertFalse(entry.date_end)
        self.assertFalse(entry.is_reduced)

    def test_changes_saved_together_count_as_one(self):
        self.assertEqual(len(self._get_entries()), 1)
        self.product.list_price = 90.0
        self.product.list_price = 80.0
        self.assertEqual(self._get_entries().mapped('price'), [80.0])

    def test_variant_fields_saved_together(self):
        """The form of a variant saves the price together with other fields of the template."""
        self._let_days_pass(5)
        self.product.write({
            'list_price': 80.0,
            'taxes_id': [Command.clear()],
            'categ_id': self.env['product.category'].create({'name': "Sale"}).id,
        })
        self.assertEqual(self._get_entries().mapped('price'), [100.0, 80.0])
        self.assertEqual(self.product.lst_price, 80.0)
        self.product.lst_price = 70.0
        self.assertEqual(self._get_entries()[-1].price, 70.0)

    def test_price_change_closes_previous_price(self):
        self._let_days_pass(5)
        self.product.list_price = 80.0
        old, new = self._get_entries()
        self.assertEqual((old.price, new.price), (100.0, 80.0))
        self.assertEqual(old.date_end, new.date_start)
        self.assertFalse(new.date_end)

    def test_other_changes_are_not_recorded(self):
        self._let_days_pass(5)
        self.product.name = "New name"
        self.History._record_all()
        self.assertEqual(len(self._get_entries()), 1)

    def test_unpublished_product_is_closed(self):
        self._let_days_pass(5)
        self.product.website_published = False
        self.assertTrue(self._get_entries().date_end)
        self.product.website_published = True
        self.assertEqual(self._get_entries().mapped(lambda e: bool(e.date_end)), [True, False])

    def test_variant_extra_price(self):
        template = self._create_template_with_sizes()
        ptav = template.attribute_line_ids.product_template_value_ids[1]
        large = ptav.ptav_product_variant_ids
        small = template.product_variant_ids - large
        self._let_days_pass(5)
        ptav.price_extra = 5.0
        self.assertEqual(self._get_entries(small).mapped('price'), [10.0])
        self.assertEqual(self._get_entries(large).mapped('price'), [10.0, 15.0])

    def test_variant_with_its_own_price(self):
        template = self._create_template_with_sizes()
        small, large = template.product_variant_ids
        self._let_days_pass(5)
        large.lst_price = 15.0
        self.assertEqual(self._get_entries(small).mapped('price'), [10.0])
        old, new = self._get_entries(large)
        self.assertEqual((old.price, new.price), (10.0, 15.0))
        self.assertEqual(old.date_end, new.date_start)
        self.assertFalse(new.date_end)

    def test_global_rule_is_recorded_by_the_scheduled_action(self):
        self._let_days_pass(5)
        with self.capture_triggers('myndaris_lowest_price.ir_cron_record_prices') as capture:
            self.env['product.pricelist.item'].create({
                'pricelist_id': self.pricelist.id,
                'compute_price': 'discount',
                'price_discount': 10,
            })
        self.assertEqual(len(capture.records), 1)
        self.assertEqual(self._get_entries().mapped('price'), [100.0])
        self.History._record_all()
        self.assertEqual(self._get_entries().mapped('price'), [100.0, 90.0])

    def test_rule_dates_are_scheduled(self):
        start = fields.Datetime.now() + timedelta(days=3)
        end = start + timedelta(days=2)
        with self.capture_triggers('myndaris_lowest_price.ir_cron_record_prices') as capture:
            self._create_discount(20, date_start=start, date_end=end)
        self.assertEqual(
            sorted(capture.records.mapped('call_at')), [start, end + timedelta(minutes=1)])

    def test_pricelists_turned_off(self):
        """Without the setting for pricelists, the shop uses the price of the product."""
        self._create_discount(20)
        self._let_days_pass(5)
        self.group_user._remove_group(self.group_product_pricelist)
        self.History._record_all()
        self.assertTrue(self._get_entries()[-1].date_end)
        entry = self.History.search([
            ('product_id', '=', self.product.id),
            ('website_id', '=', self.website.id),
            ('pricelist_id', '=', False),
        ])
        self.assertEqual(entry.mapped('price'), [100.0])
        self.assertFalse(entry.date_end)

    def test_old_prices_are_deleted(self):
        """The prices of the last two years are kept."""
        self._let_days_pass(40)
        self.product.list_price = 80.0
        self._let_days_pass(729)
        self.History.sudo()._gc_old_prices()
        self.assertEqual(self._get_entries().mapped('price'), [100.0, 80.0])
        self._let_days_pass(2)
        self.History.sudo()._gc_old_prices()
        self.assertEqual(self._get_entries().mapped('price'), [80.0])

    def test_access(self):
        self._let_days_pass(5)
        self.product.list_price = 80.0
        old, current = self._get_entries()
        salesman = new_test_user(
            self.env, 'lowest_price_salesman', groups='sales_team.group_sale_salesman')
        manager = new_test_user(
            self.env, 'lowest_price_manager', groups='sales_team.group_sale_manager')

        with self.assertRaises(AccessError):
            old.with_user(self.public_user).read(['price'])
        self.assertEqual(old.with_user(salesman).price, 100.0)
        with self.assertRaises(AccessError):
            old.with_user(salesman).unlink()
        with self.assertRaises(AccessError):
            old.with_user(manager).write({'price': 1.0})
        with self.assertRaises(UserError):
            current.with_user(manager).unlink()
        old.with_user(manager).unlink()
        self.assertFalse(old.exists())


@tagged('post_install', '-at_install')
class TestLowestPrice(LowestPriceCommon):

    def _get_text(self, product=None, **kwargs):
        product = product or self.product
        with self._mock_shop_request() as request:
            info = product.with_env(request.env)._get_combination_info_variant(**kwargs)
        return info['myndaris_lowest_price']

    def _get_shop_prices(self, template):
        """Return the prices of a product in the shop page, with the text as it is shown."""
        with self._mock_shop_request() as request:
            prices = template.with_env(request.env)._get_sales_prices(
                request.pricelist, request.fiscal_position, self.website.with_env(request.env),
            )[template.id]
            if 'myndaris_lowest_price' in prices:
                prices['myndaris_lowest_price'] = str(prices['myndaris_lowest_price'])
        return prices

    def _format(self, amount):
        return format_amount(self.env, amount, self.website.currency_id)

    def test_no_text_without_reduction(self):
        self._let_days_pass(40)
        self.product.list_price = 80.0
        self.assertFalse(self._get_text())

    def test_lowest_price_before_reduction(self):
        """Only the prices of the 30 days before the reduction count."""
        self.product.list_price = 60.0
        self._let_days_pass(20)
        self.product.list_price = 90.0
        self._let_days_pass(10)
        self.product.list_price = 100.0
        self._let_days_pass(35)
        self._create_discount(20)
        self.assertEqual(self._get_prior()['price'], 100.0)

        self.env['product.pricelist.item'].search([
            ('pricelist_id', '=', self.pricelist.id)]).unlink()
        self.product.list_price = 60.0
        self._let_days_pass(20)
        self.product.list_price = 100.0
        self._let_days_pass(5)
        self._create_discount(20)
        self.assertEqual(self._get_prior()['price'], 60.0)

    def test_text(self):
        self._let_days_pass(40)
        self._create_discount(20)
        expected = f"Lowest price in the 30 days before the reduction: {self._format(100.0)}"
        self.assertEqual(self._get_text(), expected)
        # The period counts from the start of the reduction, however long it lasts.
        self._let_days_pass(60)
        self.assertEqual(self._get_text(), expected)

        self.website.myndaris_lowest_price_text = "{price} / {days}"
        self.assertEqual(self._get_text(), f"{self._format(100.0)} / 30")
        self.website.myndaris_lowest_price_enabled = False
        self.assertFalse(self._get_text())

    def test_earlier_promotion_counts(self):
        self._let_days_pass(40)
        rule = self._create_discount(50)
        self._let_days_pass(3)
        rule.unlink()
        self._let_days_pass(10)
        self._create_discount(20)
        self.assertEqual(self._get_prior()['price'], 50.0)

    def test_progressive_reduction(self):
        self._let_days_pass(40)
        rule = self._create_discount(10)
        self._let_days_pass(5)
        rule.price_discount = 30
        self._let_days_pass(5)
        self.assertEqual(self._get_prior()['price'], 90.0)
        self.website.myndaris_lowest_price_progressive = True
        self.assertEqual(self._get_prior()['price'], 100.0)

    def test_history_shorter_than_period(self):
        self._let_days_pass(5)
        self._create_discount(20)
        self.assertEqual(self._get_prior()['since'], self.website.myndaris_price_history_start)
        self.assertIn("Lowest price recorded since", self._get_text())
        self.assertIn(self._format(100.0), self._get_text())

    def test_reduction_older_than_history(self):
        """No price is made up when the product was already reduced at installation."""
        product = self._create_product(website_published=False)
        self._create_discount(20, product=product)
        product.website_published = True
        self._let_days_pass(5)
        self.assertTrue(self._get_entries(product).is_reduced)
        self.assertFalse(self._get_text(product))

    def test_compare_list_price(self):
        self.group_user._apply_group(
            self.quick_ref('website_sale.group_product_price_comparison'))
        self._let_days_pass(40)
        self.product.write({'list_price': 70.0, 'compare_list_price': 100.0})
        self.assertTrue(self._get_entries()[-1].is_reduced)
        self.assertIn(self._format(100.0), self._get_text())

    def test_quantity_discount_is_not_a_reduction(self):
        self._let_days_pass(40)
        self._create_discount(20, min_quantity=10)
        self.assertFalse(self._get_text(add_qty=10))

    def test_unit_of_measure(self):
        """The text uses the unit chosen by the customer, like the price next to it."""
        self._let_days_pass(40)
        self._create_discount(20)
        with self._mock_shop_request() as request:
            info = self.product.with_env(request.env)._get_combination_info_variant(
                uom_id=self.uom_dozen.id)
        self.assertAlmostEqual(info['price'], 960.0)
        self.assertIn(self._format(1200.0), info['myndaris_lowest_price'])

    def test_scheduled_action_late(self):
        """The text is right even if the new price has not been recorded yet."""
        self._let_days_pass(40)
        self.env['product.pricelist.item'].create({
            'pricelist_id': self.pricelist.id,
            'compute_price': 'discount',
            'price_discount': 10,
        })
        self.assertEqual(self._get_entries().mapped('price'), [100.0])
        self.assertEqual(self._get_prior()['price'], 100.0)

    def test_new_pricelist_uses_public_prices(self):
        self._let_days_pass(40)
        sale_pricelist = self._create_pricelist(
            website_id=self.website.id, currency_id=self.pricelist.currency_id.id)
        self._create_discount(20, pricelist=sale_pricelist)
        self.assertEqual(self._get_prior(pricelist=sale_pricelist)['price'], 100.0)

    def test_new_pricelist_recorded_before_its_discount(self):
        """The public prices count for the days in which the sale pricelist did not exist."""
        self._let_days_pass(40)
        rule = self._create_discount(40)
        self._let_days_pass(10)
        rule.unlink()
        self._let_days_pass(5)
        sale_pricelist = self._create_pricelist(
            website_id=self.website.id, currency_id=self.pricelist.currency_id.id)
        self.History._record_all()
        self.assertEqual(self._get_entries(pricelist=sale_pricelist).mapped('price'), [100.0])
        self._let_days_pass(5)
        self._create_discount(20, pricelist=sale_pricelist)
        self.assertEqual(self._get_prior(pricelist=sale_pricelist)['price'], 60.0)

    def test_pricelist_used_again(self):
        """The public prices count while the sale pricelist is archived, and only then."""
        sale_pricelist = self._create_pricelist(
            website_id=self.website.id, currency_id=self.pricelist.currency_id.id)
        self.History._record_all()
        self._let_days_pass(30)
        rule = self._create_discount(70)
        self._let_days_pass(3)
        rule.unlink()
        self._let_days_pass(7)
        sale_pricelist.active = False
        self.History._record_all()
        rule = self._create_discount(40)
        self._let_days_pass(3)
        rule.unlink()
        self._let_days_pass(5)
        sale_pricelist.active = True
        self.History._record_all()
        self._let_days_pass(2)
        self._create_discount(20, pricelist=sale_pricelist)
        self.assertEqual(self._get_prior(pricelist=sale_pricelist)['price'], 60.0)

    def test_reduction_longer_than_the_retention(self):
        """The prices before a reduction are kept until it ends."""
        self._let_days_pass(40)
        rule = self._create_discount(20)
        self._let_days_pass(800)
        self.History.sudo()._gc_old_prices()
        self.assertEqual(self._get_prior()['price'], 100.0)

        rule.unlink()
        self._let_days_pass(2)
        self.History.sudo()._gc_old_prices()
        self.assertEqual(self._get_entries().mapped('price'), [80.0, 100.0])

    def test_reduction_with_a_line_per_day(self):
        """The prices converted with currency rates may change every day of a long reduction."""
        currency = self.setup_other_currency('EUR', rates=[('2000-01-01', 2.0)])
        pricelist = self._create_pricelist(website_id=self.website.id, currency_id=currency.id)
        self._create_discount(20, pricelist=pricelist)
        current = self._get_entries(pricelist=pricelist)
        self.assertTrue(current.is_reduced)

        def get_values(first_day, last_day, price, is_reduced):
            return {
                'product_id': self.product.id,
                'product_tmpl_id': self.product.product_tmpl_id.id,
                'website_id': self.website.id,
                'pricelist_id': pricelist.id,
                'currency_id': currency.id,
                'price': price,
                'is_reduced': is_reduced,
                'date_start': current.date_start - timedelta(days=first_day),
                'date_end': current.date_start - timedelta(days=last_day),
            }

        self.History.sudo().create([
            get_values(day, day - 1, current.price * (1.01 if day % 2 else 1), True)
            for day in range(1, 301)
        ])
        self.assertIsNone(self._get_prior(pricelist=pricelist))
        self.History.sudo().create(get_values(350, 300, current.price * 1.2, False))
        self.assertAlmostEqual(self._get_prior(pricelist=pricelist)['price'], current.price * 1.2)

    def test_other_pricelists_are_not_disclosed(self):
        """The prices of a pricelist for some customers are never shown to the others."""
        currency = self.setup_other_currency('EUR', rates=[('2000-01-01', 2.0)])
        private_pricelist = self._create_pricelist(
            website_id=self.website.id, currency_id=currency.id)
        self._create_discount(50, pricelist=private_pricelist)
        self._let_days_pass(40)
        sale_pricelist = self._create_pricelist(
            website_id=self.website.id, currency_id=currency.id)
        self._create_discount(20, pricelist=sale_pricelist)
        self.assertFalse(self._get_entries(pricelist=private_pricelist).is_public)
        self.assertIsNone(self._get_prior(pricelist=sale_pricelist))

        private_pricelist.selectable = True
        self.History._record_all()
        old, new = self._get_entries(pricelist=private_pricelist)
        self.assertEqual((old.is_public, new.is_public), (False, True))
        self.assertEqual(old.price, new.price)
        self.assertEqual(old.date_end, new.date_start)
        # Its price was not public before the reduction.
        self.assertIsNone(self._get_prior(pricelist=sale_pricelist))
        # The current reduction of the pricelist did not start again.
        self.assertIsNone(self._get_prior(pricelist=private_pricelist))

        self._let_days_pass(5)
        next_pricelist = self._create_pricelist(
            website_id=self.website.id, currency_id=currency.id)
        self._create_discount(20, pricelist=next_pricelist)
        self.assertEqual(self._get_prior(pricelist=next_pricelist)['price'], new.price)

    def test_replaced_default_pricelist(self):
        """The prices of the former default pricelist are still known to be public."""
        self._let_days_pass(40)
        sale_pricelist = self._create_pricelist(
            website_id=self.website.id, currency_id=self.pricelist.currency_id.id, sequence=1)
        self._create_discount(20, pricelist=sale_pricelist)
        self.History._record_all()
        self.assertTrue(self._get_entries(pricelist=sale_pricelist).is_public)
        self.assertEqual(self._get_entries().mapped('is_public'), [True, False])
        self.assertEqual(self._get_prior(pricelist=sale_pricelist)['price'], 100.0)

    def test_free_product_with_extra_fee(self):
        """A discount with a negative extra fee makes the price of a free product negative."""
        product = self._create_product(list_price=0.0)
        self._let_days_pass(40)
        self.env['product.pricelist.item'].create({
            'pricelist_id': self.pricelist.id,
            'compute_price': 'discount',
            'price_discount': 10,
            'price_surcharge': -0.01,
        })
        self.History._record_all()
        entry = self._get_entries(product)[-1]
        self.assertAlmostEqual(entry.price, -0.01)
        self.assertEqual(entry.discount, 0.0)
        self.assertEqual(self._get_prior(product)['price'], 0.0)

    def test_variants_created_on_demand(self):
        """The price of the product is used while the variant does not exist or has no history."""
        template = self._create_template_with_sizes(create_variant='dynamic')
        self.assertFalse(template.product_variant_ids)
        combination = template.attribute_line_ids.product_template_value_ids[1]
        combination.price_extra = 5.0
        entry = self.History.search([
            ('product_tmpl_id', '=', template.id), ('website_id', '=', self.website.id)])
        self.assertFalse(entry.product_id)
        self.assertEqual(entry.mapped('price'), [10.0])

        self._let_days_pass(40)
        self._create_discount(20, product_tmpl_id=template.id)
        info = self._get_info(template, combination)
        self.assertAlmostEqual(info['price'], 12.0)
        self.assertIn(self._format(15.0), info['myndaris_lowest_price'])
        prices = self._get_shop_prices(template)
        self.assertIn(self._format(10.0), prices['myndaris_lowest_price'])

        variant = template._create_product_variant(combination)
        self.assertEqual(self._get_entries(variant).mapped('price'), [12.0])
        info = self._get_info(template, combination)
        self.assertEqual(info['product_id'], variant.id)
        self.assertIn(self._format(15.0), info['myndaris_lowest_price'])

        self._let_days_pass(5)
        template.website_published = False
        self.assertFalse(self.History.search([
            ('product_tmpl_id', '=', template.id), ('date_end', '=', False)]))

    def test_variant_created_shortly_before_the_reduction(self):
        """The prices of the product count for the days in which the variant did not exist."""
        template = self._create_template_with_sizes(create_variant='dynamic')
        small, large = template.attribute_line_ids.product_template_value_ids
        large.price_extra = 5.0
        self._let_days_pass(40)
        template.list_price = 6.0
        self._let_days_pass(10)
        template.list_price = 10.0
        self._let_days_pass(8)
        variant = template._create_product_variant(large)
        template._create_product_variant(small)
        self.assertEqual(self._get_entries(variant).mapped('price'), [15.0])
        self._let_days_pass(2)

        rule = self._create_discount(20, product_tmpl_id=template.id)
        info = self._get_info(template, large)
        self.assertEqual(info['product_id'], variant.id)
        self.assertAlmostEqual(info['price'], 12.0)
        self.assertIn(self._format(11.0), info['myndaris_lowest_price'])

        # The same if only this variant is reduced.
        rule.unlink()
        self._create_discount(
            20, product_tmpl_id=template.id, product_id=variant.id,
            applied_on='0_product_variant')
        info = self._get_info(template, large)
        self.assertAlmostEqual(info['price'], 12.0)
        self.assertIn(self._format(11.0), info['myndaris_lowest_price'])

    def _get_info(self, template, combination):
        with self._mock_shop_request() as request:
            info = template.with_env(request.env)._get_combination_info(
                combination=combination.with_env(request.env))
        return info

    def test_extra_price_without_variant(self):
        attribute = self.env['product.attribute'].create({
            'name': "Engraving",
            'create_variant': 'no_variant',
            'value_ids': [Command.create({'name': "No"}), Command.create({'name': "Yes"})],
        })
        # Without the context left by the creation of the product, which skips the attribute values.
        template = self.product.product_tmpl_id.with_context(create_product_product=True)
        template.attribute_line_ids = [Command.create({
            'attribute_id': attribute.id,
            'value_ids': [Command.set(attribute.value_ids.ids)],
        })]
        ptav = template.attribute_line_ids.product_template_value_ids[1]
        ptav.price_extra = 10.0
        self._let_days_pass(40)
        self._create_discount(20)
        with self._mock_shop_request() as request:
            info = template.with_env(request.env)._get_combination_info(
                combination=ptav.with_env(request.env), product_id=template.product_variant_id.id)
        self.assertAlmostEqual(info['price'], 88.0)
        self.assertIn(self._format(110.0), info['myndaris_lowest_price'])

    def test_taxes_included(self):
        self.website.show_line_subtotals_tax_selection = 'tax_included'
        self.product.taxes_id = self.env['account.tax'].create({
            'name': "Test 10%",
            'amount': 10.0,
            'price_include_override': 'tax_excluded',
            'company_id': self.website.company_id.id,
            'tax_group_id': self.env['account.tax.group'].create({
                'name': "Test tax group",
                'company_id': self.website.company_id.id,
            }).id,
        })
        self._let_days_pass(40)
        self._create_discount(20)
        self.assertIn(self._format(110.0), self._get_text())

    def test_shop_prices(self):
        self._let_days_pass(40)
        self._create_discount(20)
        template = self.product.product_tmpl_id
        self.assertIn(
            self._format(100.0), self._get_shop_prices(template)['myndaris_lowest_price'])
        self.website.myndaris_lowest_price_in_shop = False
        self.assertNotIn('myndaris_lowest_price', self._get_shop_prices(template))

    def test_shop_texts_are_computed_when_shown(self):
        """The shop also asks for the prices of all its products, only to know which are reduced."""
        self._let_days_pass(40)
        self._create_discount(20)
        self._create_discount(20, product=self.service_product)
        templates = (self.product + self.service_product).product_tmpl_id
        Website = self.env.registry['website']
        with (
            self._mock_shop_request() as request,
            patch.object(
                Website, '_myndaris_get_prior_prices', autospec=True,
                side_effect=Website._myndaris_get_prior_prices,
            ) as get_prior_prices,
        ):
            prices = templates.with_env(request.env)._get_sales_prices(
                request.pricelist, request.fiscal_position, self.website.with_env(request.env))
            get_prior_prices.assert_not_called()
            for template in templates:
                self.assertIn("Lowest price", prices[template.id]['myndaris_lowest_price'])
            get_prior_prices.assert_called_once()

    def test_main_unit_is_a_packaging(self):
        """When the website does not sell the unit of the product, the shop shows the price of the
        packaging. The history keeps the price of the unit."""
        self._enable_uom()
        self.product.product_tmpl_id.uom_ids = self.uom_dozen
        self.website.restricted_uom_ids = self.uom_unit
        self._let_days_pass(40)
        self._create_discount(20)
        self.assertEqual(
            [round(price, 2) for price in self._get_entries().mapped('price')], [100.0, 80.0])
        self.assertIn(self._format(1200.0), self._get_text())
        prices = self._get_shop_prices(self.product.product_tmpl_id)
        self.assertAlmostEqual(prices['price_reduce'], 960.0)
        self.assertIn(self._format(1200.0), prices['myndaris_lowest_price'])

    def test_hidden_zero_price(self):
        """A price of zero that the shop hides is not recorded."""
        self.website.write({'prevent_sale': True, 'prevent_sale_for': 'zero_price'})
        self._let_days_pass(5)
        self.product.list_price = 0.0
        entry = self._get_entries()
        self.assertEqual(entry.mapped('price'), [100.0])
        self.assertTrue(entry.date_end)

    def test_products_snippet_without_variants(self):
        """The building block can show one card per product instead of one per variant."""
        template = self._create_template_with_sizes(list_price=50.0)
        template.attribute_line_ids.product_template_value_ids[1].price_extra = 5.0
        self._let_days_pass(40)
        self._create_discount(20, product=template.product_variant_ids[0])
        values = self._get_snippet_values(template)
        self.assertEqual(values['_record'], template)
        self.assertTrue(values['has_discounted_price'])
        self.assertIn(self._format(50.0), values['myndaris_lowest_price'])

    def test_products_snippet_compare_list_price(self):
        """The building block also crosses out the "Compare to Price" of the product."""
        self.group_user._apply_group(
            self.quick_ref('website_sale.group_product_price_comparison'))
        template = self._create_template_with_sizes(list_price=50.0)
        self._let_days_pass(40)
        template.write({'list_price': 40.0, 'compare_list_price': 60.0})
        values = self._get_snippet_values(template)
        self.assertFalse(values['has_discounted_price'])
        self.assertIn(self._format(50.0), values['myndaris_lowest_price'])

    def _get_snippet_values(self, template):
        """Return the values of the only card shown for a product, without its variants."""
        snippet_filter = self.env.ref('website_sale.dynamic_filter_newest_arrivals')
        with self._mock_shop_request(user=self.env.user) as request:
            [values] = snippet_filter.with_env(request.env).with_context(
                hide_variants=True, product_limit=16,
            )._filter_records_to_values(
                template.product_variant_ids.with_env(request.env), is_sample=False)
        return values

    def test_settings_constraints(self):
        with self.assertRaises(ValidationError):
            self.website.myndaris_lowest_price_days = 15
        with self.assertRaises(ValidationError):
            self.website.myndaris_lowest_price_text = "Lowest price"
