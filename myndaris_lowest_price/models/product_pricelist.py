from odoo import api, models

# Fields that change the prices of a pricelist, how they are shown, where it is used, or who can
# get it.
PRICE_FIELDS = {
    'active', 'code', 'company_id', 'country_group_ids', 'currency_id', 'selectable', 'sequence',
    'tax_display', 'website_id',
}


class ProductPricelist(models.Model):
    _inherit = 'product.pricelist'

    @api.model_create_multi
    def create(self, vals_list):
        pricelists = super().create(vals_list)
        self.env['myndaris.price.history']._schedule_recording()
        return pricelists

    def write(self, vals):
        res = super().write(vals)
        if not PRICE_FIELDS.isdisjoint(vals):
            self.env['myndaris.price.history']._schedule_recording()
        return res
