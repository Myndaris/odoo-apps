from markupsafe import Markup

from odoo import fields, models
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

    # The next two methods raise instead of returning a quantity of 0 because other modules (e.g.
    # the event tickets) go on with their own records when the product is not added.

    def _create_new_cart_line(self, product_id, quantity, uom_id, **kwargs):
        """Override of `website_sale` to refuse more products while the shop is closed."""
        if quantity > 0:
            self._myndaris_check_can_add_to_cart()
        return super()._create_new_cart_line(product_id, quantity, uom_id, **kwargs)

    def _cart_update_order_line(self, order_line, quantity, **kwargs):
        """Override of `website_sale` to refuse higher quantities while the shop is closed.

        Removing products or lowering their quantity is always possible.
        """
        if quantity > order_line.product_uom_qty:
            self._myndaris_check_can_add_to_cart()
        return super()._cart_update_order_line(order_line, quantity, **kwargs)

    def _cart_update_line_quantity(
        self, line_id, quantity, myndaris_warn_if_closed=False, **kwargs
    ):
        """Override of `website_sale` to keep the quantity and return a warning, instead of raising,
        when the customer raises it in the page of the cart while the shop is closed."""
        warning = ''
        if myndaris_warn_if_closed and self.website_id._myndaris_is_shop_closed():
            line = self.order_line.filtered(lambda sol: sol.id == line_id)
            if line and quantity > line.product_uom_qty:
                quantity = line.product_uom_qty
                warning = self.website_id._myndaris_get_vacation_text()
        values = super()._cart_update_line_quantity(line_id, quantity, **kwargs)
        if warning:
            values['warning'] = warning
        return values

    def _myndaris_check_can_add_to_cart(self):
        """Raise the notice of the holiday if the website of the cart is closed."""
        self.ensure_one()
        if self.website_id._myndaris_is_shop_closed():
            raise UserError(self.website_id._myndaris_get_vacation_text())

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

    def _send_order_notification_mail(self, mail_template, **kwargs):
        """Override of `sale` to tell the customer that the order ships after the holiday."""
        self.ensure_one()
        order = self
        if mail_template:
            lang = self.partner_id.lang or self.env.lang
            if note := self.with_context(lang=lang)._myndaris_get_vacation_note():
                order = self.with_context(myndaris_vacation_note=note)
        return super(SaleOrder, order)._send_order_notification_mail(mail_template, **kwargs)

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
