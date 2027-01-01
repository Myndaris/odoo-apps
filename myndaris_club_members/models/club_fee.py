from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_amount, format_date

MAX_REMINDERS = 3
PAID_STATES = ('paid', 'in_payment', 'invoicing_legacy')


class ClubFee(models.Model):
    _name = 'myndaris.club.fee'
    _description = "Membership Fee"
    _order = 'date_start desc, id desc'
    _check_company_auto = True

    name = fields.Char(string="Members", compute='_compute_name', store=True)
    member_ids = fields.Many2many(
        comodel_name='myndaris.club.member', relation='myndaris_club_fee_member_rel', column1='fee_id',
        column2='member_id', string="Members Covered", required=True, check_company=True)
    type_id = fields.Many2one(
        comodel_name='myndaris.club.type', string="Membership Type", required=True, index=True,
        check_company=True, ondelete='restrict')
    company_id = fields.Many2one(
        comodel_name='res.company', required=True, index=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    payer_id = fields.Many2one(
        comodel_name='res.partner', string="Invoiced to", compute='_compute_payer_id', store=True, readonly=False,
        precompute=True, check_company=True, index='btree_not_null')
    date_start = fields.Date(string="From", required=True)
    date_end = fields.Date(string="To", help="Empty if the membership has no end.")
    date_due = fields.Date(
        string="Pay before", required=True, index=True, compute='_compute_date_due', store=True, readonly=False,
        precompute=True, help="Once the invoice is confirmed, it is the due date of the invoice.")
    amount = fields.Monetary(string="Fee")
    joining_amount = fields.Monetary(string="Joining Fee")
    total = fields.Monetary(compute='_compute_total', store=True)
    total_included = fields.Monetary(string="Total with Taxes", compute='_compute_total_included')
    invoice_id = fields.Many2one(
        comodel_name='account.move', string="Invoice", readonly=True, copy=False, index='btree_not_null',
        ondelete='set null', check_company=True)
    is_paid_by_hand = fields.Boolean(string="Paid without an Invoice", readonly=True, copy=False)
    is_cancelled = fields.Boolean(string="Cancelled", readonly=True, copy=False)
    state = fields.Selection(
        selection=[
            ('to_invoice', "To Invoice"),
            ('draft', "Draft Invoice"),
            ('open', "To Pay"),
            ('paid', "Paid"),
            ('cancel', "Cancelled"),
        ],
        string="Status", compute='_compute_state', store=True, index=True)
    is_overdue = fields.Boolean(string="Overdue", compute='_compute_is_overdue', search='_search_is_overdue')
    reminder_count = fields.Integer(string="Reminders", readonly=True, copy=False)
    last_reminder_date = fields.Date(string="Last Reminder", readonly=True, copy=False)
    no_reminders = fields.Boolean(
        string="Without Automatic Reminders", copy=False, help="You can still send them by hand.")

    # === COMPUTES AND CHECKS === #

    @api.depends('member_ids.name')
    def _compute_name(self):
        for fee in self:
            fee.name = ", ".join(name for name in fee.member_ids.mapped('name') if name)

    @api.depends('member_ids')
    def _compute_payer_id(self):
        for fee in self:
            fee.payer_id = fee.payer_id or fee.member_ids[:1].payer_id

    @api.depends('amount', 'joining_amount')
    def _compute_total(self):
        for fee in self:
            fee.total = fee.amount + fee.joining_amount

    @api.depends('amount', 'joining_amount', 'type_id.product_id.taxes_id')
    def _compute_total_included(self):
        for fee in self:
            fee.total_included = fee.type_id._get_total_with_taxes(fee.amount, fee.joining_amount)

    @api.depends('invoice_id.state', 'invoice_id.invoice_date_due')
    def _compute_date_due(self):
        for fee in self:
            invoice = fee.invoice_id
            fee.date_due = invoice.state == 'posted' and invoice.invoice_date_due or fee.date_due

    @api.depends('invoice_id.state', 'invoice_id.payment_state', 'is_paid_by_hand', 'is_cancelled', 'total')
    def _compute_state(self):
        for fee in self:
            invoice = fee.invoice_id
            if fee.is_cancelled:
                fee.state = 'cancel'
            elif fee.is_paid_by_hand or not fee.total:
                fee.state = 'paid'
            elif not invoice or invoice.state == 'cancel':
                fee.state = 'to_invoice'
            elif invoice.payment_state in PAID_STATES:
                fee.state = 'paid'
            elif invoice.payment_state == 'reversed':
                # A credit note for the whole invoice
                fee.state = 'cancel'
            else:
                fee.state = 'open' if invoice.state == 'posted' else 'draft'

    @api.depends('state', 'date_due')
    def _compute_is_overdue(self):
        for fee in self:
            today = (fee.company_id or self.env.company)._get_myndaris_club_today()
            fee.is_overdue = fee.state not in ('paid', 'cancel') and bool(fee.date_due) and fee.date_due < today

    def _search_is_overdue(self, operator, value):
        if operator not in ('=', '!=', 'in'):
            return NotImplemented
        wanted = True in value if operator == 'in' else bool(value) == (operator == '=')
        today = self.env.company._get_myndaris_club_today()
        if wanted:
            return [('state', 'not in', ('paid', 'cancel')), ('date_due', '<', today)]
        return ['|', ('state', 'in', ('paid', 'cancel')), ('date_due', '>=', today)]

    @api.constrains('date_start', 'date_end', 'amount', 'joining_amount')
    def _check_values(self):
        for fee in self:
            if fee.date_end and fee.date_end < fee.date_start:
                raise ValidationError(self.env._("The fee cannot end before it starts."))
            if fee.amount < 0 or fee.joining_amount < 0:
                raise ValidationError(self.env._("The amount of a fee cannot be negative."))

    @api.constrains('member_ids', 'type_id', 'date_start', 'date_end', 'is_cancelled')
    def _check_overlap(self):
        for fee in self:
            others = fee.member_ids.fee_ids.filtered(lambda other, fee=fee: (
                other != fee and other.type_id == fee.type_id and other.state != 'cancel'
                and (not fee.date_end or other.date_start <= fee.date_end)
                and (not other.date_end or other.date_end >= fee.date_start)
            ))
            if others and fee.state != 'cancel':
                raise ValidationError(self.env._(
                    "%(member)s already has a fee of this type for those dates (from %(date)s).",
                    member=(others.member_ids & fee.member_ids)[:1].name,
                    date=format_date(self.env, others[0].date_start)))

    # === CRUD === #

    @api.model_create_multi
    def create(self, vals_list):
        fees = super().create(vals_list)
        fees._check_invoice_access()
        return fees

    def write(self, vals):
        result = super().write(vals)
        if 'invoice_id' in vals:
            self._check_invoice_access()
        return result

    def _check_invoice_access(self):
        """The emails about a fee take the private link of its invoice: only for those who can see the invoice."""
        if not self.env.su and self.invoice_id:
            self.invoice_id.check_access('read')

    @api.ondelete(at_uninstall=False)
    def _unlink_except_invoiced(self):
        if any(fee.invoice_id and fee.invoice_id.state != 'cancel' for fee in self):
            raise UserError(self.env._("This fee has an invoice. Cancel the invoice or create a credit note."))

    # === INVOICES === #

    def _create_invoices(self, post=False):
        """Create one customer invoice for each person who pays, with a line for each fee.

        :param bool post: confirm the invoices
        :rtype: account.move
        """
        fees = self.filtered(lambda fee: fee.state == 'to_invoice')
        if not fees:
            raise UserError(self.env._("These fees already have an invoice or do not need one."))
        without_payer = fees.filtered(lambda fee: not fee.payer_id)
        if without_payer:
            raise UserError(self.env._("Choose who pays the fee of %s.", without_payer[0].name))
        invoices = self.env['account.move']
        for (company, payer), group in fees.grouped(lambda fee: (fee.company_id, fee.payer_id)).items():
            lines = []
            for fee in group.with_context(lang=payer.lang or self.env.lang):
                lines += fee._get_invoice_lines()
            invoice = self.env['account.move'].with_company(company).create({
                'move_type': 'out_invoice',
                'partner_id': payer.id,
                'company_id': company.id,
                'currency_id': company.currency_id.id,
                'invoice_date': company._get_myndaris_club_today() if post else False,
                'invoice_payment_term_id': False,
                'invoice_date_due': max(group.mapped('date_due')),
                'invoice_line_ids': [(0, 0, line) for line in lines],
            })
            # sudo: whoever can invoice may be a user of the club who cannot change the fees
            group.sudo().invoice_id = invoice
            invoices |= invoice
        if post:
            invoices.action_post()
        return invoices

    def _get_invoice_lines(self):
        """The lines of the invoice, in the language of the context."""
        self.ensure_one()
        lines = [{
            'product_id': self.type_id.product_id.id,
            'name': f"{self.type_id.name}, {self._get_period_text()}\n{self.name}",
            'quantity': 1,
            'price_unit': self.amount,
        }]
        if self.joining_amount:
            lines.append({
                'product_id': self.type_id.product_id.id,
                'name': f"{self.env._('Joining fee')}\n{self.name}",
                'quantity': 1,
                'price_unit': self.joining_amount,
            })
        return lines

    def _get_period_text(self, lang=None):
        """For example "01/01/2027 - 12/31/2027"."""
        self.ensure_one()
        lang = lang or self.env.lang
        start = format_date(self.env, self.date_start, lang_code=lang)
        if not self.date_end:
            return self.with_context(lang=lang).env._("from %s, for life", start)
        return f"{start} - {format_date(self.env, self.date_end, lang_code=lang)}"

    def action_create_invoice(self):
        """Draft invoices, so that the treasurer can check them."""
        return self._get_invoice_action(self._create_invoices())

    def action_open_invoice(self):
        return self._get_invoice_action(self.invoice_id)

    @api.model
    def _get_invoice_action(self, invoices):
        action = {
            'type': 'ir.actions.act_window',
            'name': self.env._("Fee Invoices"),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', invoices.ids)],
            'context': {'create': False, 'default_move_type': 'out_invoice'},
        }
        if len(invoices) == 1:
            action.update(view_mode='form', res_id=invoices.id)
        return action

    # === PAYMENT WITHOUT AN INVOICE === #

    def action_mark_paid(self):
        if any(fee.state != 'to_invoice' for fee in self):
            raise UserError(self.env._(
                "Only the fees without an invoice can be marked as paid here. For the others, register the payment "
                "on the invoice."))
        self.is_paid_by_hand = True

    def action_cancel(self):
        if any(fee.state not in ('to_invoice', 'paid') or fee.state == 'paid' and fee.invoice_id for fee in self):
            raise UserError(self.env._(
                "A fee with an invoice is cancelled from the invoice: cancel it or create a credit note."))
        self.is_cancelled = True

    def action_reset(self):
        """Undo "Mark as paid" and "Cancel"."""
        self.write({'is_paid_by_hand': False, 'is_cancelled': False})

    # === EMAILS === #

    def _get_mail_fees(self):
        """The fees of one email: all the ones of the same invoice."""
        self.ensure_one()
        invoice = self.invoice_id
        if not invoice or invoice.state == 'cancel':
            return self
        return self.search([('invoice_id', '=', invoice.id)])

    def _get_mail_payment_url(self):
        """The page of the invoice, where it can be downloaded and paid online if the club has that option."""
        self.ensure_one()
        # sudo: the link goes in an email to the customer of the invoice
        invoice = self.sudo().invoice_id
        if invoice.state != 'posted':
            return False
        return f"{invoice.get_base_url()}{invoice.get_portal_url()}"

    def _get_mail_total(self):
        self.ensure_one()
        fees = self._get_mail_fees()
        # sudo: the amount with taxes and without what has already been paid
        invoice = self.sudo().invoice_id
        total = invoice.amount_residual if invoice.state == 'posted' else sum(fees.mapped('total_included'))
        return format_amount(self.env, total, self.currency_id, lang_code=self.payer_id.lang or self.env.lang)

    def _send_fee_mail(self, template_xmlid):
        """Send an email to whoever pays, only one for each invoice.

        :return: the fees that the emails are about
        :rtype: myndaris.club.fee
        """
        # sudo: the users of the club can only send these templates
        template = self.env.ref(template_xmlid).sudo()
        sent = self.browse()
        for fee in self:
            if fee in sent or fee.state not in ('to_invoice', 'open') or not fee.payer_id.email:
                continue
            template.send_mail(fee.id, email_layout_xmlid='mail.mail_notification_light')
            sent |= fee._get_mail_fees()
        return sent

    def action_send_fee(self):
        """Email the amount and the last day to pay, before the fee is unpaid."""
        sent = self._send_fee_mail('myndaris_club_members.mail_template_fee')
        return self.env['myndaris.club.member']._notify_sent(len(sent & self), len(self - sent))

    def _send_reminders(self):
        sent = self._send_fee_mail('myndaris_club_members.mail_template_fee_reminder')
        # sudo: the users of the club can send reminders, but not change the fees
        for fee in sent.sudo():
            fee.write({
                'reminder_count': fee.reminder_count + 1,
                'last_reminder_date': fee.company_id._get_myndaris_club_today(),
            })
        return sent

    def action_send_reminder(self):
        sent = self._send_reminders()
        return self.env['myndaris.club.member']._notify_sent(len(sent & self), len(self - sent))

    @api.model
    def _cron_send_reminders(self):
        """Remind the unpaid fees up to three times, always with some days between two emails."""
        for company in self.env['res.company'].search([('myndaris_club_reminders', '=', True)]):
            limit = company._get_myndaris_club_today() - timedelta(days=company.myndaris_club_reminder_days)
            self.search([
                ('company_id', '=', company.id),
                ('no_reminders', '=', False),
                ('state', 'in', ('to_invoice', 'open')),
                ('date_due', '<=', limit),
                ('reminder_count', '<', MAX_REMINDERS),
                '|', ('last_reminder_date', '=', False), ('last_reminder_date', '<=', limit),
            ]).filtered(lambda fee: any(
                member.state != 'left' or member.leave_reason != 'deceased' for member in fee.member_ids
            ))._send_reminders()
