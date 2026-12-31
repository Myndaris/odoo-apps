from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    cookie_consent_enabled = fields.Boolean(
        related='website_id.cookie_consent_enabled', readonly=False)
    cookie_consent_layout = fields.Selection(
        related='website_id.cookie_consent_layout', readonly=False)
    cookie_consent_color = fields.Char(
        related='website_id.cookie_consent_color', readonly=False)
    cookie_consent_credit = fields.Boolean(
        related='website_id.cookie_consent_credit', readonly=False)
    cookie_consent_preferences = fields.Boolean(
        related='website_id.cookie_consent_preferences', readonly=False)
    cookie_consent_statistics = fields.Boolean(
        related='website_id.cookie_consent_statistics', readonly=False)
    cookie_consent_marketing = fields.Boolean(
        related='website_id.cookie_consent_marketing', readonly=False)
    cookie_consent_block_unknown = fields.Boolean(
        related='website_id.cookie_consent_block_unknown', readonly=False)
    cookie_consent_google_advanced = fields.Boolean(
        related='website_id.cookie_consent_google_advanced', readonly=False)
    cookie_consent_days = fields.Integer(
        related='website_id.cookie_consent_days', readonly=False)
    cookie_consent_log = fields.Boolean(
        related='website_id.cookie_consent_log', readonly=False)
    cookie_consent_log_days = fields.Integer(
        related='website_id.cookie_consent_log_days', readonly=False)

    def action_cookie_consent_texts(self):
        self.ensure_one()
        return {
            'name': self.env._("Texts of the Cookie Banner"),
            'type': 'ir.actions.act_window',
            'res_model': 'website',
            'res_id': self.website_id.id,
            'views': [(self.env.ref('myndaris_cookie_consent.website_view_form_texts').id, 'form')],
            'target': 'new',
        }

    def action_cookie_consent_ask_again(self):
        self.ensure_one()
        self.website_id._cookie_consent_ask_again()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._("All visitors will see the cookie banner again on their next page."),
            },
        }
