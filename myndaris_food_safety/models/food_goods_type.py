from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .food_equipment import LIMIT_TYPES, get_limit_text


class FoodGoodsType(models.Model):
    _name = 'myndaris.food.goods.type'
    _description = "Food Safety Goods Type"
    _order = 'sequence, id'

    name = fields.Char("Name", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', "Company", index=True)
    has_temperature = fields.Boolean("Check the temperature", default=True)
    unit = fields.Selection([('c', "°C"), ('f', "°F")], "Unit", required=True, default='c')
    limit_type = fields.Selection(LIMIT_TYPES, "Limit", required=True, default='max')
    limit_min = fields.Float("Lowest value", digits=(6, 1))
    limit_max = fields.Float("Highest value", digits=(6, 1))
    limit_text = fields.Char("Limits", compute='_compute_limit_text')

    @api.depends('has_temperature', 'unit', 'limit_type', 'limit_min', 'limit_max')
    @api.depends_context('lang')
    def _compute_limit_text(self):
        for goods in self:
            goods.limit_text = goods.has_temperature and get_limit_text(
                self.env, goods.unit, goods.limit_type, goods.limit_min, goods.limit_max)

    @api.constrains('limit_type', 'limit_min', 'limit_max')
    def _check_limits(self):
        for goods in self:
            if goods.limit_type == 'between' and goods.limit_min > goods.limit_max:
                raise ValidationError(self.env._("The lowest value cannot be above the highest one."))
