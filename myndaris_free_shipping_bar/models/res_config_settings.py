from odoo import api, fields, models

from .website import COLOR_RE, get_contrast_ratio


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_fsb_enabled = fields.Boolean(related='website_id.myndaris_fsb_enabled', readonly=False)
    myndaris_fsb_without_address = fields.Boolean(
        related='website_id.myndaris_fsb_without_address', readonly=False)
    myndaris_fsb_text_missing = fields.Char(
        related='website_id.myndaris_fsb_text_missing', readonly=False)
    myndaris_fsb_text_reached = fields.Char(
        related='website_id.myndaris_fsb_text_reached', readonly=False)
    myndaris_fsb_background_color = fields.Char(
        related='website_id.myndaris_fsb_background_color', readonly=False)
    myndaris_fsb_text_color = fields.Char(
        related='website_id.myndaris_fsb_text_color', readonly=False)
    myndaris_fsb_bar_color = fields.Char(
        related='website_id.myndaris_fsb_bar_color', readonly=False)
    myndaris_fsb_has_threshold = fields.Boolean(
        string="A Delivery Method Has a Free Shipping Amount",
        compute='_compute_myndaris_fsb_has_threshold')
    myndaris_fsb_low_contrast = fields.Boolean(
        string="The Text Is Hard to Read", compute='_compute_myndaris_fsb_low_contrast')

    @api.depends('website_id')
    def _compute_myndaris_fsb_has_threshold(self):
        for config in self:
            config.myndaris_fsb_has_threshold = (
                bool(config.website_id) and config.website_id._myndaris_fsb_has_threshold())

    @api.depends('myndaris_fsb_background_color', 'myndaris_fsb_text_color')
    def _compute_myndaris_fsb_low_contrast(self):
        for config in self:
            colors = (config.myndaris_fsb_background_color, config.myndaris_fsb_text_color)
            config.myndaris_fsb_low_contrast = (
                all(color and COLOR_RE.fullmatch(color) for color in colors)
                and get_contrast_ratio(*colors) < 4.5)

    def action_myndaris_fsb_translate_texts(self):
        """Open the texts of the website, where each one can be translated."""
        self.ensure_one()
        view = self.env.ref('myndaris_free_shipping_bar.website_view_form_free_shipping_texts')
        return {
            'name': self.env._("Texts of the Free Shipping Bar"),
            'type': 'ir.actions.act_window',
            'res_model': 'website',
            'res_id': self.website_id.id,
            'view_mode': 'form',
            'views': [(view.id, 'form')],
            # Not in a dialog: the settings would keep the old texts and could save them again.
            'target': 'current',
        }
