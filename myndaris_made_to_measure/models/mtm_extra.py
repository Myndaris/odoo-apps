from odoo import api, fields, models
from odoo.exceptions import ValidationError


class MtmExtra(models.Model):
    _name = 'myndaris.mtm.extra'
    _description = "Made-to-Measure Extra"
    _order = 'sequence, id'

    product_tmpl_id = fields.Many2one('product.template', "Product", required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    # Odoo 20 would call the extras of a duplicated product "Left (copy)"
    name = fields.Char(required=True, translate=True, copy=True)
    choice_id = fields.Many2one(
        'myndaris.mtm.choice', "Choice", ondelete='restrict',
        help="Extras with the same choice are alternatives: the customer picks exactly one of them, "
             "for example Left or Right for the control side. Leave it empty for an optional extra.",
    )
    kind = fields.Selection(
        [
            ('fixed', "Fixed amount"),
            ('width', "Per metre of width"),
            ('height', "Per metre of height"),
            ('perimeter', "Per metre of perimeter"),
            ('area', "Per square metre"),
            ('percent', "% of the size price"),
        ],
        string="Price Type", required=True, default='fixed',
    )
    amount = fields.Float(digits='Product Price', help="It can be negative to give a discount.")
    is_default = fields.Boolean("Selected", help="Selected from the start. The customer can change it.")
    currency_id = fields.Many2one(related='product_tmpl_id.currency_id')

    @api.constrains('kind', 'product_tmpl_id')
    def _check_kind(self):
        for extra in self:
            if extra.product_tmpl_id.mtm_pricing == 'length' and extra.kind in ('height', 'perimeter', 'area'):
                raise ValidationError(self.env._(
                    "The extra “%s” needs a width and a height, but this product is sold by the linear metre.",
                    extra.name,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        extras = super().create(vals_list)
        extras.product_tmpl_id._mtm_update_list_price()
        return extras

    def write(self, vals):
        templates = self.product_tmpl_id
        res = super().write(vals)
        (templates | self.product_tmpl_id)._mtm_update_list_price()
        return res

    def unlink(self):
        """Extras already used in orders are archived, so that the orders keep them."""
        templates = self.product_tmpl_id
        used = self.env['sale.order.line'].sudo().search([('mtm_extra_ids', 'in', self.ids)]).mtm_extra_ids & self.sudo()
        used.active = False
        res = super(MtmExtra, self - used).unlink()
        templates._mtm_update_list_price()
        return res

    def _mtm_get_amount(self, size_price, width, height, area):
        """Amount of the extra for one piece. The measures are in metres."""
        self.ensure_one()
        factor = {
            'fixed': 1,
            'width': width,
            'height': height,
            'perimeter': 2 * (width + height),
            'area': area,
            'percent': size_price / 100,
        }[self.kind]
        return self.amount * factor
