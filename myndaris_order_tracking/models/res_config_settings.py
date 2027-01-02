from odoo import fields, models

from .website import TRACKING_URL


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_tracking_enabled = fields.Boolean(related='website_id.myndaris_tracking_enabled', readonly=False)
    myndaris_tracking_identify = fields.Selection(related='website_id.myndaris_tracking_identify', readonly=False)
    myndaris_tracking_all_orders = fields.Boolean(
        related='website_id.myndaris_tracking_all_orders', readonly=False)
    myndaris_tracking_show_products = fields.Boolean(
        related='website_id.myndaris_tracking_show_products', readonly=False)
    myndaris_tracking_delivery_means = fields.Selection(
        related='website_id.myndaris_tracking_delivery_means', readonly=False)
    myndaris_tracking_arrival_days = fields.Integer(
        related='website_id.myndaris_tracking_arrival_days', readonly=False)
    myndaris_tracking_max_days = fields.Integer(related='website_id.myndaris_tracking_max_days', readonly=False)
    myndaris_tracking_intro = fields.Text(related='website_id.myndaris_tracking_intro', readonly=False)
    myndaris_tracking_contact_text = fields.Text(
        related='website_id.myndaris_tracking_contact_text', readonly=False)
    myndaris_tracking_contact_email = fields.Char(
        related='website_id.myndaris_tracking_contact_email', readonly=False)
    myndaris_tracking_contact_phone = fields.Char(
        related='website_id.myndaris_tracking_contact_phone', readonly=False)
    myndaris_tracking_footer = fields.Boolean(related='website_id.myndaris_tracking_footer', readonly=False)
    myndaris_tracking_menu = fields.Boolean(related='website_id.myndaris_tracking_menu', readonly=False)
    myndaris_tracking_mail_button = fields.Boolean(
        related='website_id.myndaris_tracking_mail_button', readonly=False)
    myndaris_tracking_note_mail = fields.Boolean(related='website_id.myndaris_tracking_note_mail', readonly=False)
    myndaris_tracking_credit = fields.Boolean(related='website_id.myndaris_tracking_credit', readonly=False)

    def action_open_myndaris_tracking_page(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f"{self.website_id.get_base_url()}{TRACKING_URL}",
            'target': 'new',
        }

    def action_open_myndaris_tracking_mail(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.template',
            'view_mode': 'form',
            'res_id': self.env['ir.model.data']._xmlid_to_res_id('myndaris_order_tracking.mail_template_news'),
        }
