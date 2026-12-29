import logging
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.tools import format_datetime

_logger = logging.getLogger(__name__)

# Window in which an identical statement is considered a double click, not a new one.
DUPLICATE_MINUTES = 10

# Limits of the automatic acknowledgements, because anyone can fill in the public form with the email
# address of someone else. Over them the statement is registered all the same and the customer sees
# the same page, but the team has to check the request and send the acknowledgement.
MAX_UNMATCHED_PER_ADDRESS_DAY = 10
MAX_UNMATCHED_PER_HOUR = 30
MAX_PER_ORDER_DAY = 10


class WithdrawalRequest(models.Model):
    _name = 'myndaris.withdrawal.request'
    _description = "Withdrawal Request"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'submitted_at desc, id desc'
    _check_company_auto = True

    name = fields.Char(string="Reference", required=True, readonly=True, copy=False, default="/")
    state = fields.Selection(
        selection=[
            ('new', "New"),
            ('in_progress', "In Progress"),
            ('done', "Done"),
            ('rejected', "Not Applicable"),
        ],
        string="Status",
        required=True,
        default='new',
        copy=False,
        index=True,
        tracking=True,
    )

    # What the customer stated. Kept exactly as submitted.
    submitted_at = fields.Datetime(
        string="Submitted On", required=True, readonly=True, copy=False, default=fields.Datetime.now)
    timezone = fields.Char(string="Time Zone", readonly=True)
    customer_name = fields.Char(string="Customer Name", required=True, readonly=True)
    email = fields.Char(string="Email", required=True, readonly=True, index=True)
    order_reference = fields.Char(string="Order Number Given", required=True, readonly=True)
    details = fields.Text(string="Customer Comments", readonly=True)
    email_matches_order = fields.Boolean(
        string="Email Matches the Order", readonly=True, copy=False,
        help="Whether the email address was the one of the order when the customer sent the "
             "statement. If it was not, the automatic acknowledgement does not repeat the comments.",
    )
    lang = fields.Char(string="Language", readonly=True)

    order_id = fields.Many2one(
        comodel_name='sale.order',
        string="Sales Order",
        ondelete='set null',
        index=True,
        tracking=True,
        check_company=True,
        help="Order found with the order number and the email address given by the customer. "
             "If it is empty, look for the order and set it by hand.",
    )
    partner_id = fields.Many2one(
        related='order_id.partner_id', string="Customer", store=True, index=True)
    website_id = fields.Many2one(
        comodel_name='website', string="Website", ondelete='set null', readonly=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, readonly=True, index=True,
        default=lambda self: self.env.company)
    user_id = fields.Many2one(
        comodel_name='res.users',
        string="Responsible",
        domain="[('share', '=', False), ('company_ids', 'in', company_id)]",
        index=True,
        tracking=True,
    )
    deadline = fields.Datetime(
        string="Estimated End of Period",
        compute='_compute_deadline',
        store=True,
        help="Estimated from the delivery (or order) date and the website settings. "
             "It is empty when there is no order or when its delivery is not complete.",
    )
    is_late = fields.Boolean(
        string="After the Estimated Period", compute='_compute_is_late', store=True)
    acknowledged_at = fields.Datetime(
        string="Acknowledgement Sent On", readonly=True, copy=False,
        help="When the acknowledgement of receipt was handed over to the outgoing mail queue.")

    # === COMPUTE METHODS === #

    @api.depends('order_id')
    def _compute_deadline(self):
        for withdrawal in self:
            order_sudo = withdrawal.order_id.sudo()
            withdrawal.deadline = order_sudo._get_withdrawal_deadline() if order_sudo else False

    @api.depends('deadline', 'submitted_at')
    def _compute_is_late(self):
        for withdrawal in self:
            withdrawal.is_late = bool(
                withdrawal.deadline
                and withdrawal.submitted_at
                and withdrawal.submitted_at > withdrawal.deadline
            )

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', "/") == "/":
                company_id = vals.get('company_id') or self.env.company.id
                vals['name'] = self.env['ir.sequence'].with_company(company_id).next_by_code(
                    'myndaris.withdrawal.request') or "/"
        return super().create(vals_list)

    # === ACTION METHODS === #

    def action_start(self):
        self.write({'state': 'in_progress'})

    def action_done(self):
        self._close('done')

    def action_reject(self):
        self._close('rejected')

    def action_reopen(self):
        self.write({'state': 'new'})

    def action_send_acknowledgement(self):
        # Someone of the team has checked the request: the comments can be sent.
        for withdrawal in self.with_context(withdrawal_send_details=True):
            withdrawal._send_acknowledgement()

    def _close(self, state):
        self.write({'state': state})
        self.activity_feedback(['mail.mail_activity_data_todo'])

    # === BUSINESS METHODS === #

    @api.model
    def _submit_withdrawal(self, vals):
        """Register the statement confirmed by a customer, acknowledge it and warn the team.

        Meant to be called in sudo mode by the website controller, with already validated values.

        :param dict vals: values of the request to create
        :return: the created request, or the existing one when the same statement was just sent
        :rtype: myndaris.withdrawal.request
        """
        # Store "no comments" always as an empty value, so that duplicates can be found.
        vals = {**vals, 'details': vals.get('details') or False}
        withdrawal = self._find_recent_duplicate(vals)
        if withdrawal:
            return withdrawal
        order = self.env['sale.order'].browse(vals.get('order_id') or [])
        vals['email_matches_order'] = bool(order) and order._has_withdrawal_email(vals['email'])
        withdrawal = self.with_context(
            mail_create_nosubscribe=True,
            mail_auto_subscribe_no_notify=True,  # the activity already notifies the responsible
        ).create(vals)
        # The statement is what counts: a problem with the e-mail template or with the activity must
        # never make the customer lose it.
        for step in (withdrawal._send_automatic_acknowledgement, withdrawal._notify_team):
            try:
                with self.env.cr.savepoint():
                    step()
            except Exception:
                _logger.exception("Withdrawal request %s: %s failed", withdrawal.id, step.__name__)
                withdrawal.invalidate_recordset()
        return withdrawal

    @api.model
    def _find_recent_duplicate(self, vals):
        return self.search([
            ('submitted_at', '>=', fields.Datetime.now() - timedelta(minutes=DUPLICATE_MINUTES)),
            ('email', '=', vals['email']),
            ('customer_name', '=', vals['customer_name']),
            ('order_reference', '=', vals['order_reference']),
            ('details', '=', vals['details']),
            ('order_id', '=', vals.get('order_id') or False),
            ('website_id', '=', vals.get('website_id') or False),
        ], limit=1)

    def _send_automatic_acknowledgement(self):
        """Acknowledge the statement, unless too many e-mails have already been sent.

        When a customer with access to the order gives another email address, that address gets the
        acknowledgement without the comments and the one of the order gets a complete copy.
        """
        self.ensure_one()
        if self._is_acknowledgement_limit_reached():
            _logger.warning(
                "Withdrawal request %s: too many requests, the acknowledgement has to be sent by hand",
                self.id)
            return
        self._send_acknowledgement()
        copy_to = not self.email_matches_order and self._get_acknowledgement_copy_address()
        if copy_to:
            self.with_context(withdrawal_send_details=True)._send_acknowledgement(email_to=copy_to)

    def _get_acknowledgement_copy_address(self):
        """Return the address of the order, unless its customer has already got too many e-mails."""
        self.ensure_one()
        if not self.order_id or self.search_count([
            ('id', '!=', self.id),
            ('order_id', '=', self.order_id.id),
            ('acknowledged_at', '!=', False),
            ('submitted_at', '>=', fields.Datetime.now() - timedelta(days=1)),
        ]) >= MAX_PER_ORDER_DAY:
            return False
        return self.order_id._get_withdrawal_email()

    def _is_acknowledgement_limit_reached(self):
        self.ensure_one()
        now = fields.Datetime.now()
        last_day = [
            ('id', '!=', self.id),
            ('acknowledged_at', '!=', False),
            ('email_matches_order', '=', self.email_matches_order),
            ('submitted_at', '>=', now - timedelta(days=1)),
        ]
        if self.email_matches_order:
            # The false statements about other orders never affect the customer of this one.
            return self.search_count(
                [*last_day, ('order_id', '=', self.order_id.id)]) >= MAX_PER_ORDER_DAY
        return (
            self.search_count([*last_day, ('email', '=', self.email)]) >= MAX_UNMATCHED_PER_ADDRESS_DAY
            or self.search_count(
                [*last_day, ('submitted_at', '>=', now - timedelta(hours=1))]) >= MAX_UNMATCHED_PER_HOUR
        )

    def _can_acknowledge_details(self):
        """Whether the acknowledgement can greet the customer and repeat their comments.

        The comments are free text: do not let anyone send it from the address of the shop to an
        email address that has nothing to do with the order.
        """
        self.ensure_one()
        return self.email_matches_order or bool(self.env.context.get('withdrawal_send_details'))

    def _send_acknowledgement(self, email_to=None):
        """Queue the acknowledgement of receipt and ask the mail queue to run right away.

        :param str email_to: recipient, if it is not the address given by the customer
        """
        self.ensure_one()
        template = self.env.ref(
            'myndaris_withdrawal_button.mail_template_withdrawal_acknowledgement',
            raise_if_not_found=False)
        if not template:
            _logger.warning(
                "Withdrawal request %s: the acknowledgement e-mail template is missing", self.id)
            return
        # The recipient never depends on the template: with its option "Default Recipients", Odoo
        # would write to the contact of the order instead of the address given by the customer.
        # Salespeople may use the template from the form view, but cannot read outgoing mails.
        template.sudo().send_mail(
            self.id, email_values={'email_to': email_to or self.email, 'recipient_ids': []})
        self.sudo().acknowledged_at = fields.Datetime.now()
        cron = self.env.ref('mail.ir_cron_mail_scheduler_action', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _get_team_user(self):
        """Return the first user who can take care of the request.

        :rtype: res.users
        """
        self.ensure_one()
        website = self.website_id
        managers = self.env.ref('sales_team.group_sale_manager').users.sorted('id')
        candidates = [
            website.withdrawal_user_id, self.order_id.user_id, website.salesperson_id, *managers]
        for user in candidates:
            if user and website._can_receive_withdrawals(user, self.company_id):
                return user
        return self.env['res.users']

    def _notify_team(self):
        """Mark the order and create the activity, in the language of the responsible."""
        self.ensure_one()
        user = self._get_team_user()
        lang = (user.partner_id or self.company_id.partner_id).lang or self.env.lang
        withdrawal = self.with_context(lang=lang)
        if withdrawal.order_id:
            withdrawal.order_id._message_log(body=withdrawal.env._(
                "The customer submitted the withdrawal request %s on the website.",
                withdrawal._get_html_link(),
            ))
        if not user:
            return
        withdrawal.user_id = user
        if not withdrawal.order_id:
            note = withdrawal.env._(
                "No order matches the number and the email address given. "
                "Check them and set the order by hand.")
        elif withdrawal.is_late:
            note = withdrawal.env._(
                "The estimated withdrawal period of this order was over. "
                "Check whether the withdrawal applies.")
        else:
            note = withdrawal.env._("Check the request and reply to the customer.")
        withdrawal.activity_schedule(
            'mail.mail_activity_data_todo',
            summary=withdrawal.env._(
                "Withdrawal from order %s", withdrawal.order_id.name or withdrawal.order_reference),
            note=note,
            user_id=user.id,
        )

    def _get_submitted_at_text(self):
        """Return the submission date and time, always with its time zone, for the customer.

        :rtype: str
        """
        self.ensure_one()
        tz = self.timezone if self.timezone in pytz.all_timezones_set else 'UTC'
        text = format_datetime(
            self.env, self.submitted_at, tz=tz, dt_format='long', lang_code=self.lang or None)
        return f"{text} ({tz})"

    def _message_get_suggested_recipients(self):
        recipients = super()._message_get_suggested_recipients()
        self._message_add_suggested_recipient(
            recipients, email=self.email, lang=self.lang, reason=_("Customer"))
        return recipients
