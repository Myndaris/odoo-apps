from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_guarantee_enabled = fields.Boolean(
        related='website_id.myndaris_guarantee_enabled', readonly=False)
    myndaris_guarantee_on_product = fields.Boolean(
        related='website_id.myndaris_guarantee_on_product', readonly=False)
    myndaris_guarantee_in_checkout = fields.Boolean(
        related='website_id.myndaris_guarantee_in_checkout', readonly=False)
    myndaris_guarantee_in_footer = fields.Boolean(
        related='website_id.myndaris_guarantee_in_footer', readonly=False)
    myndaris_guarantee_in_email = fields.Boolean(
        related='website_id.myndaris_guarantee_in_email', readonly=False)
    myndaris_guarantee_link_text = fields.Char(
        related='website_id.myndaris_guarantee_link_text', readonly=False)
    myndaris_guarantee_fallback_lang = fields.Selection(
        related='website_id.myndaris_guarantee_fallback_lang', readonly=False)

    def action_myndaris_view_notice(self):
        """ Open the notice page of the chosen website, which may not be the one of this address. """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/website/force/{self.website_id.id}?path=/legal-guarantee',
            'target': 'new',
        }
