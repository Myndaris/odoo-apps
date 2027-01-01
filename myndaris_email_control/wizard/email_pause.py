from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MyndarisEmailPause(models.TransientModel):
    _name = 'myndaris.email.pause'
    _description = "Pause the Emails to Customers"

    company_ids = fields.Many2many(
        'res.company', 'myndaris_email_pause_company_rel', string="Companies", required=True,
        default=lambda self: self.env.company)
    until = fields.Datetime(
        string="Until", required=True, default=lambda self: self._default_until(),
        help="The emails start again by themselves at that moment.")
    several_companies = fields.Boolean(default=lambda self: len(self.env.user.company_ids) > 1)
    queue_count = fields.Integer(compute='_compute_queue_count')

    @api.model
    def _default_until(self):
        """The same time of tomorrow, up to the next exact hour."""
        return fields.Datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1, hours=1)

    @api.depends('until')
    def _compute_queue_count(self):
        count = self.env['mail.mail'].sudo().search_count([('state', '=', 'outgoing')])
        self.queue_count = count

    def action_pause(self):
        self.ensure_one()
        if self.until <= fields.Datetime.now():
            raise UserError(_("Choose a date in the future."))
        self.company_ids.write({'myndaris_email_pause_until': self.until})
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_view_queue(self):
        """Emails that were created before the pause and are waiting for the mail server."""
        action = self.env['ir.actions.act_window']._for_xml_id('mail.action_view_mail_mail')
        action['domain'] = [('state', '=', 'outgoing')]
        action['context'] = {}
        action['target'] = 'current'
        return action
