from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    myndaris_vacation_ship_date = fields.Date(
        string="Announced Shipping Date",
        help="The order was placed during the shop holiday, and the customer was told that it ships"
             " from this day.",
        readonly=True,
        copy=False,
    )

    # === CUSTOMERS CANNOT BUY === #

    def _cart_update(self, product_id, line_id=None, add_qty=0, set_qty=0, **kwargs):
        """Override of `website_sale` to refuse more products while the shop is closed.

        Removing products or lowering their quantity is always possible. It raises instead of
        returning a quantity of 0 because other modules (e.g. the event tickets) go on with their
        own records when the product is not added.
        """
        self.ensure_one()
        is_closed = self.website_id._myndaris_is_shop_closed()
        old_quantities = {
            line.id: line.product_uom_qty for line in self.order_line
        } if is_closed else {}
        values = super()._cart_update(
            product_id, line_id=line_id, add_qty=add_qty, set_qty=set_qty, **kwargs)
        if is_closed and values.get('line_id'):
            line = self.order_line.browse(values['line_id']).exists()
            if line.product_uom_qty > old_quantities.get(line.id, 0):
                raise UserError(self.website_id._myndaris_get_vacation_text())
        return values

    def _check_cart_is_ready_to_be_paid(self):
        """Override of `website_sale` to refuse new payments while the shop is closed.

        Payments that had already started are not affected: their orders are confirmed as usual.
        """
        self._myndaris_check_shop_open()
        return super()._check_cart_is_ready_to_be_paid()

    def _myndaris_check_shop_open(self):
        """Raise the notice of the holiday if the website of the order is closed."""
        self.ensure_one()
        if self.website_id._myndaris_is_shop_closed():
            raise ValidationError(self.website_id._myndaris_get_vacation_text())

    # === ORDERS SHIP LATER === #

    def action_quotation_sent(self):
        """Override of `sale` to keep the shipping date of the orders that wait for their payment,
        such as a wire transfer."""
        self._myndaris_save_vacation_ship_date()
        return super().action_quotation_sent()

    def action_confirm(self):
        """Override of `sale` to keep the shipping date of the orders placed during the holiday."""
        self._myndaris_save_vacation_ship_date()
        return super().action_confirm()

    def _myndaris_save_vacation_ship_date(self):
        """Save on the orders the shipping date that their customers are told.

        The dates of the holiday change later. `myndaris_withdrawal_button`, if it is installed, uses
        this date so that the withdrawal period does not end before the products arrive.
        """
        for order in self:
            if not order.website_id or not order._has_deliverable_products():
                continue
            vacation = order.website_id._myndaris_get_vacation()
            if vacation and vacation['active'] and vacation['mode'] == 'delayed':
                order.myndaris_vacation_ship_date = vacation['back']

    def _myndaris_get_vacation_note(self):
        """Return the line about the holiday for this order, in the current language."""
        self.ensure_one()
        if not self.website_id or not self._has_deliverable_products():
            return ''
        return self.website_id._myndaris_get_vacation_order_text()

    def _send_order_notification_mail(self, mail_template):
        """Override of `sale` to tell the customer that the order ships after the holiday."""
        self.ensure_one()
        order = self
        if mail_template:
            lang = self.partner_id.lang or self.env.lang
            if note := self.with_context(lang=lang)._myndaris_get_vacation_note():
                order = self.with_context(myndaris_vacation_note=note)
        return super(SaleOrder, order)._send_order_notification_mail(mail_template)

    @api.returns('mail.message', lambda value: value.id)
    def message_post(self, **kwargs):
        """Override of `sale` to put the line about the holiday above the text of the email.

        The email templates are not changed: they can be edited by the user.
        """
        note = self.env.context.get('myndaris_vacation_note')
        if not note:
            return super().message_post(**kwargs)
        kwargs['body'] = Markup(
            '<p style="margin: 0 0 16px 0; font-size: 13px;"><strong>%s</strong></p>%s'
        ) % (note, kwargs.get('body') or '')
        order = self.with_context(myndaris_vacation_note=False)
        return super(SaleOrder, order).message_post(**kwargs)
