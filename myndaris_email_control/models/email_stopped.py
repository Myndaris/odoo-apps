from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

DEFAULT_DAYS = 90


class MyndarisEmailStopped(models.Model):
    _name = 'myndaris.email.stopped'
    _description = "Stopped Email"
    _order = 'id desc'

    rule_id = fields.Many2one('myndaris.email.rule', string="Email", readonly=True, ondelete='set null', index=True)
    title = fields.Char(string="Email Stopped", compute='_compute_title')
    app_id = fields.Many2one(related='rule_id.app_id', store=True)
    reason = fields.Selection([
        ('switch', "Switched off"),
        ('pause', "Paused"),
    ], required=True, readonly=True)
    audience = fields.Selection([
        ('external', "Customers"),
        ('internal', "Colleagues"),
    ], string="For", readonly=True)
    recipient_count = fields.Integer(string="Recipients", readonly=True, help="How many people did not receive it.")
    res_model = fields.Char(string="Technical Name of the Document", readonly=True)
    res_id = fields.Many2oneReference(string="Document ID", model_field='res_model', readonly=True)
    document_name = fields.Char(string="Document", compute='_compute_document_name')
    company_id = fields.Many2one('res.company', readonly=True, ondelete='cascade', index=True)
    mail_id = fields.Many2one('mail.mail', readonly=True, ondelete='set null', index='btree_not_null')

    @api.depends('rule_id')
    def _compute_title(self):
        for log in self:
            log.title = log.rule_id.name or _("Other email of an app")

    @api.depends('res_model', 'res_id')
    def _compute_document_name(self):
        for log in self:
            name = False
            if log.res_model in self.env:
                label = self.env['ir.model']._get(log.res_model).name
                record = self.env[log.res_model].browse(log.res_id).exists() if log.res_id else False
                if record:
                    name = f'{label}: {record.sudo().display_name}'
                else:
                    name = _("%s (deleted)", label) if log.res_id else label
            log.document_name = name or _("No document")

    def action_open_document(self):
        self.ensure_one()
        if self.res_model not in self.env or not self.res_id or not self.env[self.res_model].browse(self.res_id).exists():
            raise UserError(_("The document of this email does not exist any more."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'views': [(False, 'form')],
        }

    @api.autovacuum
    def _gc_stopped(self):
        """Delete the empty shells of the stopped emails and the old lines of the log."""
        lines = self.search([('mail_id', '!=', False)], limit=10000)
        lines.mail_id.unlink()
        days = int(self.env['ir.config_parameter'].sudo().get_param('myndaris_email_control.log_days') or DEFAULT_DAYS)
        self.search([('create_date', '<', fields.Datetime.now() - timedelta(days=max(days, 1)))], limit=100000).unlink()
