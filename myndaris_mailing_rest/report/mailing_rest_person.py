from odoo import _, api, fields, models
from odoo.tools import SQL


class MailingRestPerson(models.Model):
    """Recipients of a mailing who are resting. The list is calculated every time for the mailing of the context."""
    _name = 'myndaris.mailing.rest.person'
    _description = "Person Resting from Mailings"
    _auto = False
    _order = 'free_date DESC, id'

    name = fields.Char("Name", compute='_compute_name')
    email = fields.Char("Email", readonly=True)
    received = fields.Integer("Received", readonly=True, help="Mailings received during the days of the limit.")
    last_date = fields.Datetime("Last email", readonly=True)
    last_mailing_id = fields.Many2one('mailing.mailing', string="Last mailing", readonly=True)
    free_date = fields.Date("Can receive again", readonly=True, help="From that day the person can receive mailings again.")

    @property
    def _table_sql(self):
        people = self._get_mailing()._myndaris_rest_people_sql() if self._get_mailing() else None
        return SQL("(%s)", people or SQL(
            "SELECT NULL::integer AS id, NULL::varchar AS email, NULL::integer AS received, NULL::timestamp AS last_date,"
            " NULL::integer AS last_mailing_id, NULL::date AS free_date WHERE FALSE"))

    @api.model
    def _get_mailing(self):
        mailing_id = self.env.context.get('myndaris_rest_mailing_id')
        mailing = self.env['mailing.mailing'].browse(mailing_id if isinstance(mailing_id, int) else []).exists()
        mailing.check_access('read')
        return mailing

    def _compute_name(self):
        recipients = self.env[self._get_mailing().mailing_model_real].browse(self.ids)
        names = {recipient.id: recipient.display_name for recipient in recipients}
        for person in self:
            person.name = names.get(person.id)

    def action_open_recipient(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Recipient"),
            'res_model': self._get_mailing().mailing_model_real,
            'res_id': self.id,
            'view_mode': 'form',
        }
