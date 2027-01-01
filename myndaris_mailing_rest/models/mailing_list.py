from odoo import fields, models


class MailingList(models.Model):
    _inherit = 'mailing.list'

    myndaris_rest_exempt = fields.Boolean(
        "Ignore the rest period",
        help="People in this list receive every mailing sent to the list, even if they have already reached the limit.")
