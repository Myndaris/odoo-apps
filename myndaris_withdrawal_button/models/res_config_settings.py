from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    withdrawal_enabled = fields.Boolean(related='website_id.withdrawal_enabled', readonly=False)
    withdrawal_period_days = fields.Integer(
        related='website_id.withdrawal_period_days', readonly=False)
    withdrawal_margin_days = fields.Integer(
        related='website_id.withdrawal_margin_days', readonly=False)
    withdrawal_user_id = fields.Many2one(related='website_id.withdrawal_user_id', readonly=False)
    withdrawal_button_label = fields.Char(
        related='website_id.withdrawal_button_label', readonly=False)
    withdrawal_note = fields.Text(related='website_id.withdrawal_note', readonly=False)

    def action_open_withdrawal_mail_template(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.template',
            'view_mode': 'form',
            'res_id': self.env['ir.model.data']._xmlid_to_res_id(
                'myndaris_withdrawal_button.mail_template_withdrawal_acknowledgement'),
        }
