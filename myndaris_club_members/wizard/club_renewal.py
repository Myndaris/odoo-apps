from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class ClubRenewal(models.TransientModel):
    _name = 'myndaris.club.renewal'
    _description = "Renewals"

    company_id = fields.Many2one(
        comodel_name='res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    member_ids = fields.Many2many(
        comodel_name='myndaris.club.member', string="Only These Members",
        help="If it is empty, all the members of the club are checked.")
    type_ids = fields.Many2many(
        comodel_name='myndaris.club.type', string="Membership Types", help="If it is empty, all of them.")
    until = fields.Date(
        string="Fees That Start until", required=True,
        default=lambda self: self.env.company._get_myndaris_club_today() + timedelta(days=30))
    line_ids = fields.One2many(
        comodel_name='myndaris.club.renewal.line', inverse_name='renewal_id', string="Fees",
        compute='_compute_line_ids', store=True, readonly=False)
    mode = fields.Selection(
        selection=[
            ('invoice', "Create and confirm the invoices"),
            ('draft', "Create draft invoices, to check them first"),
            ('fee', "Only write the fees down, without invoices"),
            ('paid', "They have already paid, without invoices"),
        ],
        string="What to Do", required=True, default=lambda self: self._get_default_mode())
    send_mail = fields.Boolean(
        string="Email the Fee", help="Whoever pays receives the amount, the last day to pay and a link to the invoice.")
    line_count = fields.Integer(string="Number of Fees", compute='_compute_total')
    total = fields.Monetary(compute='_compute_total')
    has_taxes = fields.Boolean(compute='_compute_total')

    @api.model
    def _get_default_mode(self):
        return 'invoice' if self.env.user.has_group('account.group_account_invoice') else 'fee'

    @api.depends('company_id', 'member_ids', 'type_ids', 'until')
    def _compute_line_ids(self):
        for renewal in self:
            lines = [(5, 0, 0)]
            if renewal.until:
                domain = [('company_id', '=', renewal.company_id.id), ('state', '!=', 'left')]
                if renewal.member_ids:
                    domain.append(('id', 'in', renewal.member_ids.ids))
                if renewal.type_ids:
                    domain.append(('type_id', 'in', renewal.type_ids.ids))
                members = self.env['myndaris.club.member'].search(domain)
                lines += [(0, 0, values) for values in members._get_next_fees(renewal.until)]
            renewal.line_ids = lines

    @api.depends('line_ids.total', 'line_ids.total_included')
    def _compute_total(self):
        for renewal in self:
            lines = renewal.line_ids
            renewal.line_count = len(lines)
            renewal.total = sum(lines.mapped('total_included'))
            renewal.has_taxes = any(line.total_included != line.total for line in lines)

    def action_confirm(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(self.env._("There is no fee to create up to that day."))
        if self.mode in ('invoice', 'draft') and not self.env.user.has_group('account.group_account_invoice'):
            raise AccessError(self.env._("You need access to Invoicing to create the invoices."))
        fees = self.env['myndaris.club.fee'].create([line._get_fee_values() for line in self.line_ids])
        if self.mode == 'paid':
            # sudo: the users of the club can register members who have already paid
            fees.sudo().is_paid_by_hand = True
        elif self.mode != 'fee':
            # The fees with nothing to pay need no invoice
            to_invoice = fees.filtered(lambda fee: fee.state == 'to_invoice')
            if to_invoice:
                to_invoice._create_invoices(post=self.mode == 'invoice')
        if self.send_mail and self.mode in ('invoice', 'fee'):
            fees._send_fee_mail('myndaris_club_members.mail_template_fee')
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_club_members.action_club_fee')
        action.update({'domain': [('id', 'in', fees.ids)], 'context': {'create': False}})
        return action


class ClubRenewalLine(models.TransientModel):
    _name = 'myndaris.club.renewal.line'
    _description = "Renewals: Fee"

    renewal_id = fields.Many2one(comodel_name='myndaris.club.renewal', required=True, ondelete='cascade')
    member_ids = fields.Many2many(comodel_name='myndaris.club.member', string="Members", required=True)
    type_id = fields.Many2one(comodel_name='myndaris.club.type', string="Membership Type", required=True)
    company_id = fields.Many2one(comodel_name='res.company')
    currency_id = fields.Many2one(related='company_id.currency_id')
    payer_id = fields.Many2one(comodel_name='res.partner', string="Invoiced to")
    date_start = fields.Date(string="From", required=True)
    date_end = fields.Date(string="To")
    date_due = fields.Date(string="Pay before", required=True)
    amount = fields.Monetary(string="Fee")
    joining_amount = fields.Monetary(string="Joining Fee")
    total = fields.Monetary(compute='_compute_total')
    total_included = fields.Monetary(string="Total with Taxes", compute='_compute_total')
    warning = fields.Char(string="Check", compute='_compute_warning')

    @api.depends('amount', 'joining_amount', 'type_id')
    def _compute_total(self):
        for line in self:
            line.total = line.amount + line.joining_amount
            line.total_included = line.type_id._get_total_with_taxes(line.amount, line.joining_amount)

    @api.depends('member_ids', 'type_id', 'date_start')
    def _compute_warning(self):
        """Members who are too old, or too young, for their type of membership."""
        for line in self:
            club_type = line.type_id
            names = [
                member.name for member in line.member_ids
                if member.birthdate and line.date_start and not club_type._is_age_valid(
                    member._get_age(member.birthdate, line.date_start))
            ]
            line.warning = self.env._("Age: %s", ", ".join(names)) if names else False

    def _get_fee_values(self):
        self.ensure_one()
        return {
            'member_ids': [(6, 0, self.member_ids.ids)],
            'type_id': self.type_id.id,
            'company_id': self.company_id.id,
            'payer_id': self.payer_id.id,
            'date_start': self.date_start,
            'date_end': self.date_end,
            'date_due': self.date_due,
            'amount': self.amount,
            'joining_amount': self.joining_amount,
        }
