from odoo.exceptions import AccessError, MissingError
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
            if order_sudo.website_id and order_sudo.state == 'draft':
                order_sudo._myndaris_check_shop_open()
        return super().portal_order_transaction(order_id, access_token, **kwargs)
