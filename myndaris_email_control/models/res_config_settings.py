from odoo import api, fields, models

from .email_stopped import DEFAULT_DAYS


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_email_log_days = fields.Integer(
        string="Days in the Log", default=DEFAULT_DAYS, config_parameter='myndaris_email_control.log_days')

    @api.onchange('myndaris_email_log_days')
    def _onchange_myndaris_email_log_days(self):
        if self.myndaris_email_log_days < 1:
            self.myndaris_email_log_days = 1
