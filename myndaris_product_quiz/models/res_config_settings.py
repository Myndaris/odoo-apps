from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_quiz_credit = fields.Boolean(related='website_id.myndaris_quiz_credit', readonly=False)
