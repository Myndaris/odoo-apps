from datetime import timedelta

from odoo.fields import Command

from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon


class LowestPriceCommon(WebsiteSaleCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.History = cls.env['myndaris.price.history']
        # The shop ignores the pricelists while the setting is off.
        cls._enable_pricelists()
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
            'applied_on': '1_product',
            'product_tmpl_id': (product or cls.product).product_tmpl_id.id,
            'compute_price': 'percentage',
            'percent_price': percent,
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

    def _mock_shop_request(self, pricelist=None):
        """The shop takes the pricelist and the fiscal position from the request."""
        return MockRequest(
            self.env, website=self.website,
            website_sale_current_pl=(pricelist or self.pricelist).id)

    def _get_prior(self, product=None, pricelist=None):
        product = product or self.product
        return self.website._myndaris_get_prior_prices(
            product, pricelist or self.pricelist).get(product.id)
