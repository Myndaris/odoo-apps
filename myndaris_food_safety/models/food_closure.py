from odoo import api, fields, models
from odoo.exceptions import ValidationError


class FoodClosure(models.Model):
    """Holidays and other dates on which the premises do not open."""
    _name = 'myndaris.food.closure'
    _description = "Food Safety Closed Dates"
    _order = 'date_from desc, id desc'
    _rec_name = 'date_from'

    site_id = fields.Many2one('myndaris.food.site', "Premises", required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='site_id.company_id', store=True, index=True)
    date_from = fields.Date("First day", required=True, default=fields.Date.context_today)
    date_to = fields.Date(
        "Last day", compute='_compute_date_to', store=True, readonly=False, precompute=True, required=True)
    reason = fields.Char("Reason")

    @api.depends('date_from')
    def _compute_date_to(self):
        for closure in self:
            if not closure.date_to or (closure.date_from and closure.date_to < closure.date_from):
                closure.date_to = closure.date_from

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        if any(closure.date_to < closure.date_from for closure in self):
            raise ValidationError(self.env._("The last day cannot be before the first one."))
