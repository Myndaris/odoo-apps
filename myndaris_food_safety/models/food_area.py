from odoo import fields, models
from odoo.exceptions import UserError


class FoodArea(models.Model):
    _name = 'myndaris.food.area'
    _description = "Food Safety Cleaning Area"
    _order = 'site_id, sequence, id'

    name = fields.Char("Name", required=True, translate=True, copy=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    site_id = fields.Many2one(
        'myndaris.food.site', "Premises", required=True, index=True, ondelete='cascade',
        default=lambda self: self.env['myndaris.food.site']._get_default_site())
    company_id = fields.Many2one(related='site_id.company_id', store=True, index=True)
    task_ids = fields.One2many('myndaris.food.task', 'area_id', "Cleaning tasks", copy=True)

    def write(self, vals):
        moved = self.filtered(lambda area: 'site_id' in vals and area.site_id.id != vals['site_id'])
        # sudo: count all the records, whoever registered them
        if moved and self.env['myndaris.food.cleaning'].sudo().search_count(
                [('task_id', 'in', moved.with_context(active_test=False).task_ids.ids)], limit=1):
            raise UserError(self.env._(
                "The tasks of this area already have records. Archive the area and create a new one in the other premises."))
        return super().write(vals)
