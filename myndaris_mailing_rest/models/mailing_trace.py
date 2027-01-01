from odoo import api, fields, models
from odoo.tools import SQL
from odoo.tools.sql import create_index


class MailingTrace(models.Model):
    _inherit = 'mailing.trace'

    failure_type = fields.Selection(selection_add=[('myndaris_rest', "Rest period")])

    def init(self):
        super().init()
        for name, (expressions, where) in self._myndaris_rest_indexes().items():
            create_index(self.env.cr, name, self._table, expressions, where=where)

    @api.model
    def _myndaris_rest_indexes(self):
        return {
            'mailing_trace_myndaris_rest_address_idx': (
                ["""lower(CASE WHEN email ~ '[<,;[:space:]]' THEN COALESCE(substring("""
                 """regexp_replace(email, '[^,;<>]*<', '<', 'g') from '[^[:space:],;<>"]+@[^[:space:],;<>"]+'), """
                 """email) ELSE email END)""", "sent_datetime"], ''),
            'mailing_trace_myndaris_rest_sent_idx': (["sent_datetime"], 'sent_datetime IS NOT NULL'),
        }

    @api.model
    def _myndaris_rest_address_sql(self, email):
        """Normalised address of an email column. Statistics and recipients can hold capitals, 'Name <address>' or
        several addresses: as Odoo does, only the first one counts. It has to be written exactly like the index."""
        return SQL(
            """lower(CASE WHEN %(email)s ~ '[<,;[:space:]]' THEN COALESCE(substring("""
            """regexp_replace(%(email)s, '[^,;<>]*<', '<', 'g') from '[^[:space:],;<>"]+@[^[:space:],;<>"]+'), """
            """%(email)s) ELSE %(email)s END)""", email=email)
