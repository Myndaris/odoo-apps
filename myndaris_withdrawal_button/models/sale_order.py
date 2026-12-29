import re
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.tools import email_normalize

# What an order number normally looks like: letters, digits, "/", "-" and at most one space, with
# only digits after it. No dots, so that it can never be a web address.
ORDER_REFERENCE_RE = re.compile(r'[\w/\-]{1,32}( [\d/\-]{1,16})?')
# Enough for a prefix such as "PEDIDO-", but not for a sentence.
MAX_REFERENCE_LETTERS = 8


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    withdrawal_request_ids = fields.One2many(
        comodel_name='myndaris.withdrawal.request',
        inverse_name='order_id',
        string="Withdrawal Requests",
        copy=False,
    )
    withdrawal_request_count = fields.Integer(
        string="Withdrawal Request Count",
        compute='_compute_withdrawal_request_count',
        compute_sudo=True,
    )

    @api.depends('withdrawal_request_ids')
    def _compute_withdrawal_request_count(self):
        for order in self:
            order.withdrawal_request_count = len(order.withdrawal_request_ids)

    def action_view_withdrawal_requests(self):
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': _("Withdrawal Requests"),
            'res_model': 'myndaris.withdrawal.request',
            'view_mode': 'list,form',
            'domain': [('order_id', '=', self.id)],
        }
        withdrawals = self.env['myndaris.withdrawal.request'].search(action['domain'])
        if len(withdrawals) == 1:
            action.update(view_mode='form', res_id=withdrawals.id)
        return action

    def _is_withdrawal_contract(self):
        """Whether the order is a contract concluded online: confirmed, or placed on the website and
        waiting for a payment such as a wire transfer."""
        self.ensure_one()
        if not self.website_id:
            return False
        return self.state == 'sale' or (
            self.state == 'sent'
            and any(tx.state in ('pending', 'authorized') for tx in self.sudo().transaction_ids)
        )

    def _get_withdrawal_start(self):
        """Return when the withdrawal period starts to count.

        It is the last delivery to the customer when the Inventory app handles the deliveries, and
        the order date otherwise, or the later shipping date that the customer was told if the order
        was placed during a holiday of the shop. In the warehouses that deliver in two or three
        steps, the delivery to the customer is only created when the previous step is done: a pending
        previous step (pick or pack) means that the delivery is pending too.

        :return: a datetime, or False if a delivery is still pending
        """
        self.ensure_one()
        if 'picking_ids' in self._fields:  # added by sale_stock, which is not a dependency
            transfers = self.sudo().picking_ids.filtered(lambda p: p.state != 'cancel')
            deliveries = transfers.filtered(lambda p: p.location_dest_id.usage == 'customer')
            # The goods returned by the customer can also have internal steps (quality control and
            # storage), linked to the same order: they are not part of the delivery.
            warehouses = transfers.picking_type_id.warehouse_id
            reception_types = warehouses.qc_type_id | warehouses.store_type_id
            previous_steps = transfers.filtered(
                lambda p: p.picking_type_code in ('outgoing', 'internal')
                and p.picking_type_id not in reception_types)
            if any(transfer.state != 'done' for transfer in deliveries | previous_steps):
                return False
            dates = [delivery.date_done for delivery in deliveries if delivery.date_done]
            if dates:
                return max(dates)
        # Added by myndaris_shop_vacation, which is not a dependency.
        if 'myndaris_vacation_ship_date' in self._fields and self.myndaris_vacation_ship_date:
            return max(
                self.date_order, datetime.combine(self.myndaris_vacation_ship_date, time.min))
        return self.date_order

    def _get_withdrawal_deadline(self):
        """Estimate until when the withdrawal function has to be available for the order.

        The day of the delivery does not count and the last day counts in full. A period that ends
        on a weekend is extended to the next Monday.

        :return: a datetime, or False if the period has not started or the order is not online
        """
        self.ensure_one()
        start = self.website_id and self._get_withdrawal_start()
        if not start:
            return False
        website = self.website_id
        # One more day, so that the last day is over in every time zone.
        last_day = start.date() + timedelta(
            days=website.withdrawal_period_days + website.withdrawal_margin_days)
        while last_day.weekday() >= 5:
            last_day += timedelta(days=1)
        return datetime.combine(last_day + timedelta(days=1), time(23, 59, 59))

    def _is_withdrawal_available(self):
        """Whether the customer must see the withdrawal function on this order."""
        self.ensure_one()
        if not self.website_id.withdrawal_enabled or not self._is_withdrawal_contract():
            return False
        deadline = self._get_withdrawal_deadline()
        return not deadline or fields.Datetime.now() <= deadline

    def _has_withdrawal_email(self, email):
        """Whether the email address is the one of a contact of the order."""
        self.ensure_one()
        email = email_normalize(email)
        contacts = self.partner_id | self.partner_invoice_id | self.partner_shipping_id
        return bool(email) and email in contacts.mapped('email_normalized')

    def _get_withdrawal_email(self):
        """Return the main email address of the order, or False if it has none."""
        self.ensure_one()
        contacts = self.partner_id | self.partner_invoice_id
        return next(filter(None, contacts.mapped('email_normalized')), False)

    @api.model
    def _is_withdrawal_reference_valid(self, website, reference):
        """Whether the text looks like an order number. To be called in sudo mode.

        The acknowledgement repeats it, so it must not be possible to send other texts or links with
        it. It does not tell whether the order exists. The shops can have any numbering: a number
        with another format is valid if it only differs in the digits from one of their last orders.

        :param website website: website where the statement is made
        :param str reference: order number typed by the customer
        :rtype: bool
        """
        def get_format(name):
            return re.sub(r'\d+', '0', name.casefold())

        reference = reference.strip().lstrip('#').strip()
        if (
            ORDER_REFERENCE_RE.fullmatch(reference)
            and re.search(r'\d', reference)
            and sum(char.isalpha() for char in reference) <= MAX_REFERENCE_LETTERS
        ):
            return True
        last_orders = self.search([
            ('website_id', '=', website.id),
            ('state', 'in', ('sent', 'sale')),
        ], order='id desc', limit=50)
        return get_format(reference) in {get_format(order.name) for order in last_orders}

    @api.model
    def _find_withdrawal_order(self, website, reference, email, partner=None):
        """Find the online order a customer refers to. To be called in sudo mode.

        The number alone is never enough: the order has to belong to the email address or to the
        signed-in customer.

        :param website website: website where the statement is made
        :param str reference: order number typed by the customer
        :param str email: email address typed by the customer
        :param res.partner partner: contact of the signed-in customer, if any
        :return: the order, or an empty recordset
        :rtype: sale.order
        """
        reference = reference.strip().lstrip('#').strip()
        orders = self.search([
            ('name', 'in', list({reference, reference.upper()})),
            ('website_id', '=', website.id),
            ('state', 'in', ('sent', 'sale')),
        ])
        for order in orders:
            if order._has_withdrawal_email(email):
                return order
            if partner and partner.commercial_partner_id == order.partner_id.commercial_partner_id:
                return order
        return self.browse()
