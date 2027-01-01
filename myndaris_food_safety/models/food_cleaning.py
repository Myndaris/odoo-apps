from odoo import api, fields, models


class FoodCleaning(models.Model):
    _name = 'myndaris.food.cleaning'
    _description = "Food Safety Cleaning"
    _inherit = ['myndaris.food.record.mixin']
    _order = 'date desc, id desc'
    _rec_name = 'task_id'

    _food_automatic = ('user_id', 'done_by', 'company_id', 'site_id', 'area_id', 'day')

    task_id = fields.Many2one(
        'myndaris.food.task', "Cleaning task", required=True, index=True, ondelete='restrict')
    area_id = fields.Many2one(
        'myndaris.food.area', "Area", compute='_compute_from_task', store=True, precompute=True, ondelete='restrict')
    day = fields.Date(
        "Day", compute='_compute_day', store=True, precompute=True, index=True, help="The working day of the premises: after midnight it is still the day before, until the time at which their day ends.")
    site_id = fields.Many2one(compute='_compute_from_task', store=True, precompute=True, default=None)

    @api.depends('task_id')
    def _compute_from_task(self):
        for cleaning in self:
            cleaning.area_id = cleaning.task_id.area_id
            cleaning.site_id = cleaning.task_id.site_id

    @api.depends('date', 'site_id.day_end', 'site_id.tz')
    def _compute_day(self):
        for cleaning in self:
            cleaning.day = cleaning.date and cleaning.site_id._get_working_day(cleaning.date)

    @api.depends('task_id.name', 'area_id.name')
    @api.depends_context('myndaris_food_show_area')
    def _compute_display_name(self):
        for cleaning in self:
            cleaning.display_name = cleaning.task_id.display_name

    @api.model_create_multi
    def create(self, vals_list):
        cleanings = super().create(vals_list)
        cleanings.site_id._close_reminder()
        return cleanings
