from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_pt_enabled = fields.Boolean(related='website_id.myndaris_pt_enabled', readonly=False)
    myndaris_pt_layout = fields.Selection(related='website_id.myndaris_pt_layout', readonly=False)
    myndaris_pt_position = fields.Selection(
        related='website_id.myndaris_pt_position', readonly=False)
    myndaris_pt_show_price = fields.Boolean(
        related='website_id.myndaris_pt_show_price', readonly=False)
    myndaris_pt_show_saving = fields.Boolean(
        related='website_id.myndaris_pt_show_saving', readonly=False)
    myndaris_pt_show_total = fields.Boolean(
        related='website_id.myndaris_pt_show_total', readonly=False)
    myndaris_pt_title = fields.Char(related='website_id.myndaris_pt_title', readonly=False)
    myndaris_pt_show_message = fields.Boolean(
        related='website_id.myndaris_pt_show_message', readonly=False)
    myndaris_pt_in_cart = fields.Boolean(related='website_id.myndaris_pt_in_cart', readonly=False)
    myndaris_pt_message = fields.Char(related='website_id.myndaris_pt_message', readonly=False)
    myndaris_pt_in_shop = fields.Boolean(related='website_id.myndaris_pt_in_shop', readonly=False)
    myndaris_pt_from_text = fields.Char(
        related='website_id.myndaris_pt_from_text', readonly=False)

    def action_myndaris_pt_translate_texts(self):
        """Open the texts of the website, where each one can be translated."""
        self.ensure_one()
        view = self.env.ref('myndaris_price_tiers.website_view_form_price_tiers_texts')
        return {
            'name': self.env._("Texts of the Quantity Prices"),
            'type': 'ir.actions.act_window',
            'res_model': 'website',
            'res_id': self.website_id.id,
            'view_mode': 'form',
            'views': [(view.id, 'form')],
            # Not in a dialog: the settings would keep the old texts and could save them again.
            'target': 'current',
        }
