from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools.parameters import get_parameter, set_parameter
from ..tools.pdf_content import is_without_styles

PROTECTION_PARAMETER = 'myndaris_pdf_checkup.protection'
KEEP_DAYS = 90


class PdfIncident(models.Model):
    _name = 'myndaris.pdf.incident'
    _description = "Document Printed without Design"
    _order = 'last_date desc, id desc'

    name = fields.Char(string="Document", required=True, readonly=True)
    report_id = fields.Many2one('ir.actions.report', string="Report", ondelete='set null', readonly=True)
    model_name = fields.Char(string="Type of Document", compute='_compute_model_name')
    res_model = fields.Char(string="Model", required=True, readonly=True, index=True)
    res_id = fields.Many2oneReference(string="Document ID", model_field='res_model', readonly=True)
    company_id = fields.Many2one('res.company', string="Company", readonly=True, ondelete='cascade')
    user_id = fields.Many2one('res.users', string="Printed by", readonly=True, ondelete='set null')
    last_date = fields.Datetime(string="Last Time", required=True, readonly=True)
    times = fields.Integer(string="Times", default=1, readonly=True)
    email_state = fields.Selection([
        ('none', "Not emailed"),
        ('stopped', "Email stopped"),
        ('sent', "Sent without design"),
    ], string="Email", required=True, default='none', readonly=True)

    @api.depends('report_id', 'res_model')
    def _compute_model_name(self):
        for incident in self:
            incident.model_name = incident.report_id.name or self.env['ir.model']._get(incident.res_model).name or incident.res_model

    @api.model
    def _get_protection(self):
        protection = get_parameter(self.env, PROTECTION_PARAMETER)
        return protection if protection in ('warn', 'stop') else 'off'

    @api.model
    def _set_protection(self, protection):
        set_parameter(self.env, PROTECTION_PARAMETER, protection)

    @api.model
    def _log(self, res_model, res_ids, report=None, email_state=None):
        """One line per document, however many times it is printed."""
        IncidentSudo = self.sudo()
        if res_model not in self.env:
            return IncidentSudo.browse()
        now = fields.Datetime.now()
        res_ids = [res_id for res_id in res_ids if res_id]
        known = {
            incident.res_id: incident
            for incident in IncidentSudo.search([('res_model', '=', res_model), ('res_id', 'in', res_ids)])
        }
        incidents = IncidentSudo.browse()
        for record in self.env[res_model].sudo().browse(res_ids).exists():
            incident = known.get(record.id)
            if not incident:
                company = record.company_id if 'company_id' in record else self.env['res.company']
                incident = IncidentSudo.create({
                    'name': record.display_name or str(record.id),
                    'report_id': report.id if report else False,
                    'res_model': res_model,
                    'res_id': record.id,
                    'company_id': company[:1].id,
                    'user_id': self.env.uid,
                    'last_date': now,
                    'email_state': email_state or 'none',
                })
            elif email_state:
                incident.email_state = email_state
            else:
                incident.write({'last_date': now, 'times': incident.times + 1, 'user_id': self.env.uid})
            incidents += incident
        return incidents

    def _notify_user(self):
        if not self:
            return
        if self._get_protection() == 'stop':
            advice = self.env._("Do not send it by hand: emails from Odoo with this file will be stopped. Tell your administrator.")
        else:
            advice = self.env._("Look at it before you send it, and tell your administrator.")
        self.env.user._bus_send('simple_notification', {
            'type': 'danger',
            'sticky': True,
            'title': self.env._("PDF without design: %s", ', '.join(self[:3].mapped('name'))),
            'message': advice,
        })

    def action_open_document(self):
        self.ensure_one()
        if self.res_model not in self.env or not self.env[self.res_model].browse(self.res_id).exists():
            raise UserError(self.env._("This document no longer exists."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    def action_delete_files(self):
        """Delete the files without design that Odoo keeps in the documents: with them there, it would not print others."""
        files = self.env['ir.attachment'].sudo()
        for incident in self:
            files += files.search([
                ('res_model', '=', incident.res_model),
                ('res_id', '=', incident.res_id),
                ('mimetype', '=', 'application/pdf'),
                ('id', '!=', False),  # also the files that Odoo keeps in a field, as in the invoices
            ]).filtered(lambda file: is_without_styles(file.raw.content))
        count = len(files)
        files.unlink()
        if count:
            message = self.env._("Files deleted: %s. Print or send the document again to get a new PDF.", count)
        else:
            message = self.env._("No file without design is kept in these documents. Print them again to get a new PDF.")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': 'success', 'message': message, 'next': {'type': 'ir.actions.act_window_close'}},
        }

    @api.autovacuum
    def _gc_incidents(self):
        limit = fields.Datetime.now() - timedelta(days=KEEP_DAYS)
        self.search([('last_date', '<', limit)]).unlink()
