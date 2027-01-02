from odoo import _, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_ask_name = fields.Selection(
        related='company_id.myndaris_ask_name', readonly=False, required=True)
    myndaris_ask_vat = fields.Selection(
        related='company_id.myndaris_ask_vat', readonly=False, required=True)
    myndaris_ask_email = fields.Selection(
        related='company_id.myndaris_ask_email', readonly=False, required=True)
    myndaris_ask_phone = fields.Selection(
        related='company_id.myndaris_ask_phone', readonly=False, required=True)
    myndaris_ask_website = fields.Selection(
        related='company_id.myndaris_ask_website', readonly=False, required=True)
    myndaris_ask_lang = fields.Selection(
        related='company_id.myndaris_ask_lang', readonly=False, required=True)
    myndaris_ask_address = fields.Selection(
        related='company_id.myndaris_ask_address', readonly=False, required=True)
    myndaris_ask_delivery = fields.Selection(
        related='company_id.myndaris_ask_delivery', readonly=False, required=True)
    myndaris_ask_invoice = fields.Selection(
        related='company_id.myndaris_ask_invoice', readonly=False, required=True)
    myndaris_ask_order = fields.Selection(
        related='company_id.myndaris_ask_order', readonly=False, required=True)
    myndaris_data_message = fields.Text(related='company_id.myndaris_data_message', readonly=False)
    myndaris_data_credit = fields.Boolean(
        related='company_id.myndaris_data_credit', readonly=False)
    myndaris_accept_phone = fields.Boolean(
        related='company_id.myndaris_accept_phone', readonly=False)
    myndaris_accept_website = fields.Boolean(
        related='company_id.myndaris_accept_website', readonly=False)
    myndaris_link_days = fields.Integer(related='company_id.myndaris_link_days', readonly=False)
    myndaris_reminders = fields.Selection(
        related='company_id.myndaris_reminders', readonly=False, required=True)
    myndaris_reminder_days = fields.Integer(
        related='company_id.myndaris_reminder_days', readonly=False)
    myndaris_data_keep_months = fields.Integer(
        related='company_id.myndaris_data_keep_months', readonly=False)

    def action_preview_myndaris_data_page(self):
        """Show the page with the details of the own company as an example."""
        self.ensure_one()
        return self.company_id.partner_id._myndaris_preview_action(self.company_id)

    def action_open_myndaris_data_mail(self):
        return self._open_myndaris_data_template('myndaris_data_update.mail_template_ask')

    def action_open_myndaris_data_reminder(self):
        return self._open_myndaris_data_template('myndaris_data_update.mail_template_reminder')

    def _open_myndaris_data_template(self, xmlid):
        return {
            'type': 'ir.actions.act_window',
            'name': _("Email"),
            'res_model': 'mail.template',
            'view_mode': 'form',
            'res_id': self.env.ref(xmlid).id,
        }
