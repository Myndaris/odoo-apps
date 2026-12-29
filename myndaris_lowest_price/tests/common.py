from datetime import timedelta

from odoo.fields import Command

from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


class LowestPriceCommon(WebsiteSaleCommon):
    # The tests change prices, websites and settings: the access rights have their own test.
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.History = cls.env['myndaris.price.history']
        # The shop ignores the pricelists while the setting is off.
        cls.pricelist = cls._enable_pricelists()
        cls.website.show_line_subtotals_tax_selection = 'tax_excluded'
        cls.product.write({'list_price': 100.0, 'taxes_id': [Command.clear()]})

    @classmethod
    def _get_entries(cls, product=None, pricelist=None):
        """Return the history of a variant, the oldest entry first."""
        return cls.History.search([
            ('product_id', '=', (product or cls.product).id),
            ('website_id', '=', cls.website.id),
            ('pricelist_id', '=', (pricelist or cls.pricelist).id),
        ], order='date_start, id')

    @classmethod
    def _let_days_pass(cls, days):
        """Move the whole history to the past, as if it had been recorded `days` earlier."""
        delta = timedelta(days=days)
        for entry in cls.History.sudo().search([('website_id', '=', cls.website.id)]):
            entry.write({
                'date_start': entry.date_start - delta,
                'date_end': entry.date_end and entry.date_end - delta,
            })
        cls.website.myndaris_price_history_start -= delta

    @classmethod
    def _create_discount(cls, percent, product=None, pricelist=None, **values):
        return cls.env['product.pricelist.item'].create({
            'pricelist_id': (pricelist or cls.pricelist).id,
            'product_tmpl_id': (product or cls.product).product_tmpl_id.id,
            'compute_price': 'discount',
            'price_discount': percent,
            **values,
        })

    @classmethod
    def _create_template_with_sizes(cls, create_variant='always', **values):
        """Return a published product with two sizes."""
        attribute = cls.env['product.attribute'].create({
            'name': "Test size",
            'create_variant': create_variant,
            'value_ids': [Command.create({'name': "S"}), Command.create({'name': "L"})],
        })
        return cls.env['product.template'].create({
            'name': "Shirt",
            'list_price': 10.0,
            'taxes_id': [Command.clear()],
            'website_published': True,
            'attribute_line_ids': [Command.create({
                'attribute_id': attribute.id,
                'value_ids': [Command.set(attribute.value_ids.ids)],
            })],
            **values,
        })

    def _mock_shop_request(self, user=None):
        """Request of a visitor. The shop takes the website from the context of the records: use
        them with the environment of the request."""
        return self.mock_request(user=user, website_sale_current_pl=self.pricelist.id)

    def _get_prior(self, product=None, pricelist=None):
        product = product or self.product
        return self.website._myndaris_get_prior_prices(
            product, pricelist or self.pricelist).get(product.id)
