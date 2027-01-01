from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    myndaris_club_welcome_mail = fields.Boolean(string="Send the Membership Card on Approval", default=True)
    myndaris_club_approval_fee = fields.Selection(
        selection=[
            ('write', "Only write it down"),
            ('mail', "Email the amount and the last day to pay"),
            ('invoice', "Create the invoice and email it"),
        ],
        string="First Fee on Approval", required=True, default='mail')
    myndaris_club_reminders = fields.Boolean(string="Reminders of Unpaid Fees")
    myndaris_club_reminder_days = fields.Integer(string="Days between Fee Reminders", default=7)
    myndaris_club_application_days = fields.Integer(string="Days to Keep Processed Applications", default=30)
    myndaris_club_retention_months = fields.Integer(string="Months to Keep Former Members")

    @api.constrains('myndaris_club_reminder_days', 'myndaris_club_application_days', 'myndaris_club_retention_months')
    def _check_myndaris_club_days(self):
        for company in self:
            if company.myndaris_club_reminder_days < 1:
                raise ValidationError(self.env._("Leave at least one day between two fee reminders."))
            if company.myndaris_club_application_days < 1:
                raise ValidationError(self.env._("Keep the processed applications at least one day."))
            if company.myndaris_club_retention_months < 0:
                raise ValidationError(self.env._("The months to keep the former members cannot be negative."))

    def _get_myndaris_club_today(self):
        """The current day in the time zone of the club."""
        self.ensure_one()
        # sudo: only the time zone is read, also for visitors
        timezone = self.sudo().partner_id.tz or self.env.user.tz or 'UTC'
        return fields.Datetime.context_timestamp(
            self.with_context(tz=timezone), fields.Datetime.now()).date()
