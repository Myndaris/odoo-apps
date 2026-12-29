from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class Website(models.Model):
    _inherit = 'website'

    withdrawal_enabled = fields.Boolean(string="Withdrawal Button", default=True)
    withdrawal_period_days = fields.Integer(string="Withdrawal Period (Days)", default=14)
    withdrawal_margin_days = fields.Integer(string="Extra Days for Delivery", default=7)
    withdrawal_user_id = fields.Many2one(
        comodel_name='res.users',
        string="Withdrawal Responsible",
        domain=[('share', '=', False)],
        ondelete='set null',
    )
    withdrawal_button_label = fields.Char(string="Withdrawal Button Label", translate=True)
    withdrawal_note = fields.Text(string="Withdrawal Page Information", translate=True)

    @api.constrains('withdrawal_period_days', 'withdrawal_margin_days')
    def _check_withdrawal_days(self):
        for website in self:
            if website.withdrawal_period_days < 1 or website.withdrawal_margin_days < 0:
                raise ValidationError(_(
                    "The withdrawal period must be at least one day and the extra days cannot be negative."))

    @api.constrains('withdrawal_user_id')
    def _check_withdrawal_user_id(self):
        for website in self:
            user = website.withdrawal_user_id
            if user and not website._can_receive_withdrawals(user, website.company_id):
                raise ValidationError(_(
                    "%(user)s cannot be the person in charge of the withdrawal requests: they need access "
                    "to Sales and to the company %(company)s.",
                    user=user.name, company=website.company_id.name))

    @api.model
    def _can_receive_withdrawals(self, user, company):
        """Whether the user can take care of the withdrawal requests of the company."""
        # sudo: only to check the permissions of the user, who may not be the current one.
        user_sudo = user.sudo()
        return (
            user_sudo.active
            and company in user_sudo.company_ids
            and user_sudo.has_group('sales_team.group_sale_salesman')
        )
