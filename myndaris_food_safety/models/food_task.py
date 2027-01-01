from odoo import api, fields, models
from odoo.exceptions import UserError


class FoodTask(models.Model):
    _name = 'myndaris.food.task'
    _description = "Food Safety Cleaning Task"
    _inherit = ['myndaris.food.schedule.mixin']
    _order = 'site_id, area_id, sequence, id'

    name = fields.Char("Task", required=True, translate=True, copy=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    area_id = fields.Many2one(
        'myndaris.food.area', "Area", required=True, index=True, ondelete='cascade')
    site_id = fields.Many2one(related='area_id.site_id', store=True, index=True)
    company_id = fields.Many2one(related='site_id.company_id', store=True, index=True)
    product_used = fields.Char("Product and dose", translate=True)
    instructions = fields.Text("Instructions", translate=True)
    cleaning_ids = fields.One2many('myndaris.food.cleaning', 'task_id', "Cleaning records")

    @api.depends('name', 'area_id.name')
    @api.depends_context('myndaris_food_show_area')
    def _compute_display_name(self):
        """Two areas can have the same task, such as "Floor": show the area where it is chosen."""
        show_area = self.env.context.get('myndaris_food_show_area')
        for task in self:
            task.display_name = f"{task.area_id.name}: {task.name}" if show_area and task.area_id else task.name

    def _is_planned(self):
        return super()._is_planned() and self.area_id.active

    def write(self, vals):
        if 'area_id' in vals:
            new_site = self.env['myndaris.food.area'].browse(vals['area_id']).site_id
            moved = self.filtered(lambda task: task.site_id != new_site)
            # sudo: count all the records, whoever registered them
            if moved and self.env['myndaris.food.cleaning'].sudo().search_count([('task_id', 'in', moved.ids)], limit=1):
                raise UserError(self.env._(
                    "This task already has records. Archive it and create a new one in the other premises."))
        return super().write(vals)
