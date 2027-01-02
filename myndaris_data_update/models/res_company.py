from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

ASK_MODES = [
    ('ask', "Ask to check and correct"),
    ('show', "Only show"),
    ('hide', "Do not show"),
]

# The name is always at the top of the page and in the email.
NAME_MODES = ASK_MODES[:2]

# Fewer days between two emails would be a nuisance for the customer.
MIN_REMINDER_DAYS = 3


class ResCompany(models.Model):
    _inherit = 'res.company'

    # What the page shows
    myndaris_ask_name = fields.Selection(
        NAME_MODES, string="Name on the Data Page", default='ask', required=True)
    myndaris_ask_vat = fields.Selection(
        ASK_MODES, string="Tax Number on the Data Page", default='ask', required=True)
    myndaris_ask_email = fields.Selection(
        ASK_MODES, string="Email on the Data Page", default='ask', required=True)
    myndaris_ask_phone = fields.Selection(
        ASK_MODES, string="Phone on the Data Page", default='ask', required=True)
    myndaris_ask_website = fields.Selection(
        ASK_MODES, string="Website on the Data Page", default='ask', required=True)
    myndaris_ask_lang = fields.Selection(
        ASK_MODES, string="Language on the Data Page", default='ask', required=True)
    myndaris_ask_address = fields.Selection(
        ASK_MODES, string="Address on the Data Page", default='ask', required=True)
    myndaris_ask_delivery = fields.Selection(
        ASK_MODES, string="Delivery Addresses on the Data Page", default='ask', required=True)
    myndaris_ask_invoice = fields.Selection(
        ASK_MODES, string="Contact for Invoices on the Data Page", default='ask', required=True)
    myndaris_ask_order = fields.Selection(
        ASK_MODES, string="Contact for Orders on the Data Page", default='hide', required=True)
    myndaris_data_message = fields.Text(
        string="Message on the Data Page", translate=True,
        help="Optional text at the top of the page, for example why you need the details now.")
    myndaris_data_credit = fields.Boolean(
        string='Show a small "Powered by Myndaris" link at the foot of the data page')

    # How the answers are accepted
    myndaris_accept_phone = fields.Boolean(string="Accept New Phone Numbers without Review")
    myndaris_accept_website = fields.Boolean(string="Accept New Website Addresses without Review")

    # Emails and time limits
    myndaris_link_days = fields.Integer(string="Days to Answer", default=30)
    myndaris_reminders = fields.Selection(
        [('0', "No reminders"), ('1', "One reminder"), ('2', "Two reminders")],
        string="Reminders to Check the Data", default='1', required=True)
    myndaris_reminder_days = fields.Integer(string="Days before Each Reminder", default=7)
    myndaris_data_keep_months = fields.Integer(
        string="Months to Keep the Data Checks", default=24,
        help="Finished data checks older than this are deleted. 0 keeps them forever.")

    @api.constrains(
        'myndaris_link_days', 'myndaris_reminder_days', 'myndaris_data_keep_months')
    def _check_myndaris_data_days(self):
        for company in self:
            if not 3 <= company.myndaris_link_days <= 90:
                raise ValidationError(_("The link can be valid between 3 and 90 days."))
            if not MIN_REMINDER_DAYS <= company.myndaris_reminder_days <= 60:
                raise ValidationError(_(
                    "Leave between %s and 60 days before each reminder.", MIN_REMINDER_DAYS))
            if company.myndaris_data_keep_months < 0:
                raise ValidationError(_("The months to keep the data checks cannot be negative."))
