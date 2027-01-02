import re
from collections import defaultdict
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import ValidationError

# Between the click on the button to pay and the confirmation of the payment.
PAYMENT_TIME = timedelta(minutes=30)
# The payments that place an order. The other ones were not finished, or failed.
PAID_STATES = ('pending', 'authorized', 'done')
# The empty lines at the end of a paragraph of an email
LAST_BREAKS = re.compile(r'(\s|<br\s*/?>)+$')


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    myndaris_dt_dispatch_date = fields.Date(
        string="Estimated Dispatch",
        copy=False,
        tracking=True,
        help="The date that the online shop estimated when the order was confirmed. The customer sees it"
             " in the order: change it if the dispatch is delayed.")
    myndaris_dt_arrival_from = fields.Date(
        string="Estimated Arrival",
        copy=False,
        tracking=True,
        help="The dates that the online shop estimated when the order was confirmed. The customer sees"
             " them in the order.")
    myndaris_dt_arrival_to = fields.Date(
        string="Estimated Arrival (last day)", copy=False, tracking=True)

    @api.constrains('myndaris_dt_dispatch_date', 'myndaris_dt_arrival_from', 'myndaris_dt_arrival_to')
    def _check_myndaris_dt_dates(self):
        for order in self:
            dates = [date for date in (
                order.myndaris_dt_dispatch_date,
                order.myndaris_dt_arrival_from,
                order.myndaris_dt_arrival_to,
            ) if date]
            if dates != sorted(dates):
                raise ValidationError(self.env._(
                    "The estimated dispatch of %s cannot be after its estimated arrival.", order.name))

    # === CART === #

    def _myndaris_dt_get_status(self, timetable):
        """Return what can be said about the dispatch of the whole order, which leaves when all its
        products are ready.

        :return: see `myndaris.dispatch.timetable._render_status`
        """
        self.ensure_one()
        quantities = defaultdict(float)
        for line in self.order_line:
            if line.product_id.type == 'consu' and line.product_uom_qty > 0:
                quantities[line.product_id] += line.product_uom_id._compute_quantity(
                    line.product_uom_qty, line.product_id.uom_id)
        if not quantities:
            has_services = any(line.product_id and not line.is_delivery for line in self.order_line)
            return {'kind': 'service' if has_services else 'hidden'}
        if self.carrier_id.delivery_type == 'in_store':
            return {'kind': 'pickup'}

        statuses = []
        for product, quantity in quantities.items():
            template = product.product_tmpl_id
            shortage = template._myndaris_dt_get_shortage(product, self.website_id, quantity)
            statuses.append(template._myndaris_dt_get_status(timetable, shortage))
        # A combo can have its own days of preparation, besides the ones of its products.
        for template in self.order_line.product_id.product_tmpl_id:
            if template.type == 'combo' and template._myndaris_dt_is_shipped():
                statuses.append(template._myndaris_dt_get_status(timetable))
        kinds = {status['kind'] for status in statuses}
        if kinds == {'ship'}:
            return max(statuses, key=lambda status: status['days'])
        # If the business does not want to say anything about a product, the cart does not either.
        return {'kind': 'undated' if kinds - {'ship', 'hidden'} else 'hidden'}

    def _myndaris_dt_render_cart(self):
        """Return the dispatch message of the cart, which can be empty."""
        self.ensure_one()
        timetable = self.website_id._myndaris_dt_get_timetable()
        if not timetable.in_cart:
            return ''
        country, state = self.website_id._myndaris_dt_get_destination(self)
        return timetable._render_status(
            self._myndaris_dt_get_status(timetable),
            website=self.website_id,
            country=country,
            state=state,
            order=self,
        )

    # === ESTIMATE OF THE ORDER === #

    def action_confirm(self):
        """Override of `sale` to save the estimate before the stock is reserved and the customer
        gets the email."""
        self._myndaris_dt_save_estimate()
        return super().action_confirm()

    def _myndaris_dt_save_estimate(self):
        today = fields.Date.context_today(self)
        for order in self:
            timetable = order.website_id._myndaris_dt_get_timetable()
            # A salesperson may have written another date.
            written_date = order.myndaris_dt_dispatch_date or order.myndaris_dt_arrival_from
            if not timetable.in_orders or (written_date and written_date >= today):
                continue
            estimate = {}
            status = order._myndaris_dt_get_status(timetable)
            if status['kind'] == 'ship':
                country, state = order.website_id._myndaris_dt_get_destination(order)
                estimate = timetable._get_estimate(
                    now=order._myndaris_dt_get_order_time(),
                    preparation=status['days'],
                    website=order.website_id,
                    country=country,
                    state=state,
                    order=order,
                )
            order.write({
                'myndaris_dt_dispatch_date': estimate.get('dispatch'),
                'myndaris_dt_arrival_from': estimate.get('arrival_from'),
                'myndaris_dt_arrival_to': estimate.get('arrival_to'),
            })

    def _myndaris_dt_get_order_time(self):
        """Return when the customer placed the order: a payment started before the cut-off can be
        confirmed some minutes later. Other payments, such as wire transfers, count from now."""
        self.ensure_one()
        now = fields.Datetime.now()
        transactions = self.sudo().transaction_ids.filtered(
            lambda tx: tx.state in PAID_STATES and now - PAYMENT_TIME <= tx.create_date <= now)
        return min(transactions.mapped('create_date'), default=now)

    def _myndaris_dt_get_estimate_texts(self):
        """Return the dates of the estimate, to show them to the customer.

        :return: an empty dict, or a dict with the keys `dispatch` and `arrival`, which can be empty
        """
        self.ensure_one()
        if self.state != 'sale' or not (
            self.myndaris_dt_dispatch_date or self.myndaris_dt_arrival_from
        ):
            return {}
        first_day = self.myndaris_dt_arrival_from
        last_day = self.myndaris_dt_arrival_to or first_day
        # Odoo already shows the delivery date that is agreed with the customer.
        if self.commitment_date and not (
            first_day and first_day <= self.commitment_date.date() <= last_day
        ):
            return {}
        timetables = self.env['myndaris.dispatch.timetable']
        return {
            'dispatch': self.myndaris_dt_dispatch_date
                and timetables._format_date(self.myndaris_dt_dispatch_date) or '',
            'arrival': first_day and timetables._format_date_range(first_day, last_day) or '',
        }

    def _myndaris_dt_is_waiting_for_payment(self):
        """Return whether the customer has to know that the estimate comes with the payment."""
        self.ensure_one()
        timetable = self.website_id._myndaris_dt_get_timetable()
        return (
            self.state == 'sent'
            and timetable.in_orders
            and self._myndaris_dt_get_status(timetable)['kind'] == 'ship'
        )

    # === EMAIL === #

    def _send_order_notification_mail(self, mail_template, allow_deferred_sending=True):
        """Override of `sale` to add the estimate to the email that confirms the order."""
        self.ensure_one()
        order = self
        if mail_template and self.website_id._myndaris_dt_get_timetable().in_email:
            texts = self.with_context(
                lang=self.partner_id.lang or self.env.lang)._myndaris_dt_get_estimate_texts()
            if texts:
                order = self.with_context(myndaris_dt_estimate=texts)
        return super(SaleOrder, order)._send_order_notification_mail(
            mail_template, allow_deferred_sending=allow_deferred_sending)

    def message_post(self, **kwargs):
        """Override of `sale` to add the estimate to the first paragraph of the email.

        The email templates are not changed: they can be edited by the user.
        """
        texts = self.env.context.get('myndaris_dt_estimate')
        if not texts:
            return super().message_post(**kwargs)
        order = self.with_context(myndaris_dt_estimate=False)
        note = order.env['ir.ui.view'].with_context(
            lang=self.partner_id.lang or self.env.lang,
        )._render_template('myndaris_dispatch_timer.order_estimate_email', {'texts': texts})
        paragraph, end, rest = escape(kwargs.get('body') or '').partition(Markup('</p>'))
        paragraph = Markup(LAST_BREAKS.sub('', paragraph))
        kwargs['body'] = Markup('%s<br/><br/>%s<br/><br/>%s%s') % (paragraph, note, end, rest)
        return super(SaleOrder, order).message_post(**kwargs)
