from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_recipes_credit = fields.Boolean(related='website_id.myndaris_recipes_credit', readonly=False)
