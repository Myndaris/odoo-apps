from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_resend_wait_days = fields.Integer(
        "Days before a resend", default=3, config_parameter='myndaris_resend_mailing.wait_days')
    myndaris_resend_max = fields.Integer(
        "Resends per person", default=1, config_parameter='myndaris_resend_mailing.max_resends')

    @api.constrains('myndaris_resend_wait_days', 'myndaris_resend_max')
    def _check_myndaris_resend(self):
        if any(settings.myndaris_resend_wait_days < 1 or settings.myndaris_resend_max < 1 for settings in self):
            raise ValidationError(_("The days before a resend and the resends per person must be 1 or more."))
