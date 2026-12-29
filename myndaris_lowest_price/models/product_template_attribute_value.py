from odoo import models


class ProductTemplateAttributeValue(models.Model):
    _inherit = 'product.template.attribute.value'

    def write(self, vals):
        res = super().write(vals)
        if 'price_extra' in vals:
            self.product_tmpl_id._myndaris_record_prices()
        return res
