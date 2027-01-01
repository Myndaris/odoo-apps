from datetime import timedelta

from psycopg2.errors import SerializationFailure

from odoo import api, fields, models
from odoo.tools import SQL

# A last barrier, in case somebody fills in the form from many connections.
MAX_PER_WEBSITE_HOUR = 300


class DownloadAnswer(models.Model):
    """ What a visitor writes in the form to download a document. """
    _name = 'myndaris.download.answer'
    _description = "Download Form Answer"
    _order = 'create_date desc, id desc'

    name = fields.Char(required=True, readonly=True)
    email = fields.Char(required=True, readonly=True)
    company_name = fields.Char(string="Their Company", readonly=True)
    consent_text = fields.Text(string="Accepted Text", required=True, readonly=True)
    document_ids = fields.Many2many(
        'myndaris.download', 'myndaris_download_answer_rel', 'answer_id', 'document_id', string="Documents",
        readonly=True, context={'active_test': False},
        help="The first one that they asked for, and the others with the form that they downloaded afterwards.")
    website_id = fields.Many2one('website', required=True, readonly=True, ondelete='cascade', index=True)
    company_id = fields.Many2one('res.company', string="Company", required=True, readonly=True, index=True)
    lead_id = fields.Integer(string="Opportunity Number", readonly=True, copy=False)
    has_crm = fields.Boolean(compute='_compute_has_lead')
    has_lead = fields.Boolean(compute='_compute_has_lead')

    @api.depends('lead_id')
    def _compute_has_lead(self):
        self.has_crm = 'crm.lead' in self.env
        for answer in self:
            # sudo: it only tells if the opportunity has not been deleted.
            answer.has_lead = bool(
                answer.has_crm and answer.lead_id and self.env['crm.lead'].sudo().browse(answer.lead_id).exists())

    @api.model
    def _is_hour_limit_reached(self, website):
        return self.search_count([
            ('website_id', '=', website.id), ('create_date', '>', fields.Datetime.now() - timedelta(hours=1)),
        ], limit=MAX_PER_WEBSITE_HOUR) >= MAX_PER_WEBSITE_HOUR

    def _add_document(self, document):
        """ Add a document that the same visitor downloads afterwards. The answer itself is not written, because several
        downloads at the same time would wait for each other, and some would receive an error instead of the file. """
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute(SQL(
                    """ INSERT INTO myndaris_download_answer_rel (answer_id, document_id)
                             VALUES (%s, %s)
                        ON CONFLICT DO NOTHING """, self.id, document.id), log_exceptions=False)
        except SerializationFailure:
            pass  # Another download of the same visitor has just added it.
        self.invalidate_recordset(['document_ids'])

    def _create_lead(self):
        """ Create the opportunity in the CRM, or the lead if the company works with them. """
        self.ensure_one()
        website = self.website_id
        uses_leads = self.env['res.groups']._is_feature_enabled('crm.group_use_lead')
        values = {
            'type': 'lead' if uses_leads else 'opportunity',
            'name': self.env._("Download: %s", self.document_ids[:1].name),
            'contact_name': self.name,
            'partner_name': self.company_name,
            'email_from': self.email,
            'company_id': self.company_id.id,
            'user_id': False,
        }
        # The team and the salesperson that the website gives to its contact form, if they have not been deleted.
        if 'crm_default_team_id' in website._fields:
            values['team_id'] = website.crm_default_team_id.exists().id
            values['user_id'] = website.crm_default_user_id.exists().id
        self.lead_id = self.env['crm.lead'].create(values).id

    def action_create_lead(self):
        self.ensure_one()
        self.env['crm.lead'].check_access('create')
        # sudo: nobody can change the answers by hand.
        self.sudo()._create_lead()
        return self.action_open_lead()

    def action_open_lead(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'res_id': self.lead_id,
            'views': [(False, 'form')],
        }
