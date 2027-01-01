from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_petition_privacy_url = fields.Char(related='website_id.myndaris_petition_privacy_url', readonly=False)
    myndaris_petition_hour_limit = fields.Integer(related='website_id.myndaris_petition_hour_limit', readonly=False)
    myndaris_petition_credit = fields.Boolean(related='website_id.myndaris_petition_credit', readonly=False)
