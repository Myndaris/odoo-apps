from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    form_inbox_auto_reply = fields.Boolean(related='website_id.form_inbox_auto_reply', readonly=False)
    form_inbox_reply_id = fields.Many2one(related='website_id.form_inbox_reply_id', readonly=False)
    form_inbox_hour_limit = fields.Integer(related='website_id.form_inbox_hour_limit', readonly=False)
    form_inbox_notify_user_ids = fields.Many2many(
        related='website_id.form_inbox_notify_user_ids', readonly=False)
    form_inbox_keep_days = fields.Integer(related='website_id.form_inbox_keep_days', readonly=False)
