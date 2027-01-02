from odoo.http import Controller, request, route
from odoo.osv.expression import AND

MAX_ID = 2**31 - 1


class DispatchTimer(Controller):

    @route(
        '/myndaris_dispatch_timer/message', type='json', auth='public', methods=['POST'],
        website=True, readonly=True,
    )
    def dispatch_message(self, product_template_id=None, product_id=None, quantity=1, **kwargs):
        """Return the message of a product, or the one of the cart if there is no product.

        The page asks for it when its message is no longer true.
        """
        if not product_template_id:
            order = request.website.sale_get_order()
            return order._myndaris_dt_render_cart() if order else ''

        template = request.env['product.template'].search(AND([
            request.website.sale_product_domain(),
            [('id', '=', int(self._to_number(product_template_id)))],
        ]), limit=1)
        if not template:
            return ''
        product_id = int(self._to_number(product_id))
        product = template.product_variant_ids.filtered(lambda variant: variant.id == product_id)
        return template._myndaris_dt_render(
            request.website, product, max(self._to_number(quantity), 1))

    @staticmethod
    def _to_number(value):
        """Return the number that the browser sends, or 0 if it is not valid."""
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0
        if not 0 < number <= MAX_ID:
            return 0
        return int(number) if number.is_integer() else number
