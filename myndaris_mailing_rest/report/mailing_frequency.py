from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL


class MailingFrequency(models.Model):
    """One line for each address that has received a mailing in the last year."""
    _name = 'myndaris.mailing.frequency'
    _description = "Mailing Frequency"
    _auto = False
    _order = 'received_30 DESC, received_90 DESC, last_date DESC, id'

    name = fields.Char("Name", compute='_compute_name')
    email = fields.Char("Email", readonly=True)
    received_7 = fields.Integer("Last 7 days", readonly=True, help="Mailings received in the last 7 days.")
    received_30 = fields.Integer("Last 30 days", readonly=True, help="Mailings received in the last 30 days.")
    received_90 = fields.Integer("Last 90 days", readonly=True, help="Mailings received in the last 90 days.")
    received_365 = fields.Integer("Last year", readonly=True, help="Mailings received in the last 365 days.")
    opened_90 = fields.Integer("Opened (90 days)", readonly=True, help="Mailings of the last 90 days that were opened.")
    left_out_90 = fields.Integer(
        "Left out (90 days)", readonly=True,
        help="Mailings of the last 90 days that the person did not receive because of the rest period.")
    last_date = fields.Datetime("Last email", readonly=True)
    last_mailing_id = fields.Many2one('mailing.mailing', string="Last mailing", readonly=True)
    frequency = fields.Selection([
        ('0', "No emails"),
        ('1', "1 email"),
        ('2', "2 emails"),
        ('3', "3 or 4 emails"),
        ('5', "5 to 8 emails"),
        ('9', "9 or more emails"),
    ], string="Emails in the last 30 days", readonly=True)

    @property
    def _table_sql(self):
        now = fields.Datetime.now()
        traces = self.env['mailing.trace']
        traces.flush_model()
        delivered = SQL("trace.sent_datetime IS NOT NULL AND trace.trace_status IN ('sent', 'open', 'reply')")

        def count(days, condition=delivered, date='sent_datetime'):
            return SQL("COUNT(*) FILTER (WHERE %s AND %s > %s)",
                       condition, SQL.identifier('trace', date), now - timedelta(days=days))

        return SQL(
            """(
            SELECT MAX(trace.id) FILTER (WHERE %(delivered)s) AS id,
                   %(address)s AS email,
                   %(received_7)s AS received_7,
                   %(received_30)s AS received_30,
                   %(received_90)s AS received_90,
                   COUNT(*) FILTER (WHERE %(delivered)s) AS received_365,
                   %(opened_90)s AS opened_90,
                   %(left_out_90)s AS left_out_90,
                   MAX(trace.sent_datetime) AS last_date,
                   (ARRAY_AGG(trace.mass_mailing_id ORDER BY trace.sent_datetime DESC NULLS LAST))[1] AS last_mailing_id,
                   CASE WHEN %(received_30)s >= 9 THEN '9'
                        WHEN %(received_30)s >= 5 THEN '5'
                        WHEN %(received_30)s >= 3 THEN '3'
                        ELSE %(received_30)s::varchar END AS frequency
              FROM mailing_trace trace
             WHERE trace.trace_type = 'mail'
               AND trace.is_test_trace IS NOT TRUE
               AND trace.email != ''
               AND ((trace.sent_datetime > %(year)s AND trace.trace_status IN ('sent', 'open', 'reply'))
                    OR (trace.failure_type = 'myndaris_rest' AND trace.create_date > %(quarter)s))
          GROUP BY %(address)s
            HAVING COUNT(*) FILTER (WHERE %(delivered)s) > 0
            )""",
            delivered=delivered,
            address=traces._myndaris_rest_address_sql(SQL("trace.email")),
            received_7=count(7), received_30=count(30), received_90=count(90),
            opened_90=count(90, SQL("trace.trace_status IN ('open', 'reply')")),
            left_out_90=count(90, SQL("trace.failure_type = 'myndaris_rest'"), 'create_date'),
            year=now - timedelta(days=365), quarter=now - timedelta(days=90),
        )

    def _compute_name(self):
        """Name of the recipient of the last email, if the user can see that record."""
        self.name = False
        traces = self.env['mailing.trace'].browse(self.ids)
        names = {}
        for model_name, model_traces in traces.grouped('model').items():
            if model_name not in self.env:
                continue
            recipients = self.env[model_name].browse(model_traces.mapped('res_id')).exists()._filtered_access('read')
            names.update({(model_name, recipient.id): recipient.display_name for recipient in recipients})
        for person, trace in zip(self, traces):
            person.name = names.get((trace.model, trace.res_id))

    def action_open_recipient(self):
        self.ensure_one()
        trace = self.env['mailing.trace'].browse(self.id)
        if trace.model not in self.env or not self.env[trace.model].browse(trace.res_id).exists():
            raise UserError(_("The record of this recipient no longer exists. Only the history of its address is left."))
        return trace.action_view_contact()
