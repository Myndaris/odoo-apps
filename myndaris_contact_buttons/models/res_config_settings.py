from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    contact_buttons_enabled = fields.Boolean(
        related='website_id.contact_buttons_enabled', readonly=False)
    contact_buttons_position = fields.Selection(
        related='website_id.contact_buttons_position', readonly=False)
    contact_buttons_offset = fields.Integer(
        related='website_id.contact_buttons_offset', readonly=False)
    contact_buttons_show_labels = fields.Boolean(
        related='website_id.contact_buttons_show_labels', readonly=False)
    contact_buttons_calendar_id = fields.Many2one(
        related='website_id.contact_buttons_calendar_id', readonly=False)
