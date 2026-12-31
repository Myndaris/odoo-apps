from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_calculator_retention = fields.Integer(
        related='website_id.myndaris_calculator_retention', readonly=False)
    myndaris_calculator_credit = fields.Boolean(
        related='website_id.myndaris_calculator_credit', readonly=False)
