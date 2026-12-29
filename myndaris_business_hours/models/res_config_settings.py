from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    business_hours_calendar_id = fields.Many2one(
        related='website_id.business_hours_calendar_id', readonly=False)
    business_hours_notice_enabled = fields.Boolean(
        related='website_id.business_hours_notice_enabled', readonly=False)
    business_hours_notice_days = fields.Integer(
        related='website_id.business_hours_notice_days', readonly=False)
