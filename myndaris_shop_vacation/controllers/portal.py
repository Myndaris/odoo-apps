from odoo.exceptions import AccessError, MissingError, ValidationError
from odoo.http import route

from odoo.addons.sale.controllers.portal import PaymentPortal


class PaymentPortalVacation(PaymentPortal):

    @route()
    def portal_order_transaction(self, order_id, access_token, **kwargs):
        """Override of `sale` to refuse to pay a cart of the shop through the customer portal while
        the shop is closed. Quotations sent by the company can still be paid."""
        try:
            order_sudo = self._document_check_access('sale.order', order_id, access_token)
        except (AccessError, MissingError):
            pass  # Let the original method raise the right error.
        else:
            if order_sudo.state == 'draft' and order_sudo._myndaris_is_purchase_closed():
                raise ValidationError(order_sudo.website_id._myndaris_get_vacation_text())
        return super().portal_order_transaction(order_id, access_token, **kwargs)
