from odoo import api, fields, models

from ..models.club_member import LEAVE_REASONS


class ClubLeave(models.TransientModel):
    _name = 'myndaris.club.leave'
    _description = "Leave the Club"

    member_ids = fields.Many2many(comodel_name='myndaris.club.member', string="Members", required=True)
    left_date = fields.Date(
        string="Leaving Date", required=True, default=lambda self: self.env.company._get_myndaris_club_today(),
        help="From this day, the card is not valid. It can be a future day, for example the end of the year.")
    leave_reason = fields.Selection(
        selection=LEAVE_REASONS, string="Reason", required=True, default='request')
    cancel_fees = fields.Boolean(
        string="Cancel the Fees without an Invoice", default=True,
        help="The fees with an invoice are not touched: decide in Invoicing if they have to be paid.")
    has_fees = fields.Boolean(compute='_compute_has_fees')
    stop_reminders = fields.Boolean(
        string="Stop the Reminders of Their Invoices", compute='_compute_stop_reminders', store=True, readonly=False,
        help="They have confirmed invoices that are not paid. If you do not stop them, the automatic reminders go on.")
    has_open_fees = fields.Boolean(compute='_compute_has_fees')

    def _get_fees(self, *states):
        """The fees with these states that only these members have."""
        members = self.member_ids._origin
        return members.fee_ids.filtered(lambda fee: fee.state in states and fee.member_ids <= members)

    @api.depends('member_ids')
    def _compute_has_fees(self):
        for wizard in self:
            wizard.has_fees = bool(wizard._get_fees('to_invoice'))
            wizard.has_open_fees = bool(wizard._get_fees('draft', 'open'))

    @api.depends('leave_reason')
    def _compute_stop_reminders(self):
        for wizard in self:
            wizard.stop_reminders = wizard.leave_reason == 'deceased'

    def action_confirm(self):
        self.ensure_one()
        if self.cancel_fees:
            # sudo: the users of the club can say goodbye to a member, but not change the fees
            self._get_fees('to_invoice').sudo().is_cancelled = True
        if self.stop_reminders:
            self._get_fees('draft', 'open').sudo().no_reminders = True
        self.member_ids.write({'left_date': self.left_date, 'leave_reason': self.leave_reason})
        return {'type': 'ir.actions.act_window_close'}
