from odoo import api, models

from .product_template import PRICE_FIELDS

# Fields of the variants that end up changing one of the price fields of their template.
VARIANT_PRICE_FIELDS = PRICE_FIELDS | {'lst_price', 'website_published'}


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.model_create_multi
    def create(self, vals_list):
        products = super().create(vals_list)
        self.env['myndaris.price.history']._record_changes(products)
        return products

    def write(self, vals):
        if not VARIANT_PRICE_FIELDS.isdisjoint(vals):
            # Odoo saves these fields in the template one by one, and meanwhile the variants have no
            # price to read (it would be zero): record the prices once everything is saved.
            variants = self.with_context(myndaris_skip_price_recording=True)
            res = super(ProductProduct, variants).write(vals)
            self.product_tmpl_id._myndaris_record_prices()
            return res
        res = super().write(vals)
        if (
            'product_template_attribute_value_ids' in vals
            or ('standard_price' in vals and self._myndaris_has_cost_rules())
        ):
            self.env['myndaris.price.history']._record_changes(self)
        return res

    def _myndaris_has_cost_rules(self):
        """Costs change often (e.g. on every receipt) and only matter if a price rule uses them."""
        # sudo: users who change costs may not have access to the pricelists.
        return bool(self.env['product.pricelist.item'].sudo().search_count(
            [('base', '=', 'standard_price')], limit=1))
