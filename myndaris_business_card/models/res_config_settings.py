from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_card_design = fields.Selection(
        related='website_id.myndaris_card_design', readonly=False, required=True)
    myndaris_card_own_colors = fields.Boolean(related='website_id.myndaris_card_own_colors', readonly=False)
    myndaris_card_color = fields.Char(related='website_id.myndaris_card_color', readonly=False)
    myndaris_card_color_accent = fields.Char(related='website_id.myndaris_card_color_accent', readonly=False)
    myndaris_card_self_edit = fields.Boolean(related='website_id.myndaris_card_self_edit', readonly=False)
    myndaris_card_off_message = fields.Text(related='website_id.myndaris_card_off_message', readonly=False)
    myndaris_card_erase_months = fields.Integer(related='website_id.myndaris_card_erase_months', readonly=False)
    myndaris_card_credit = fields.Boolean(related='website_id.myndaris_card_credit', readonly=False)
