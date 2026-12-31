from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_poll_credit = fields.Boolean(related='website_id.myndaris_poll_credit', readonly=False)
