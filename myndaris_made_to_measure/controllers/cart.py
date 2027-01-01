from odoo.addons.website_sale.controllers.cart import Cart


class MtmCart(Cart):

    def _prepare_order_history(self):
        """Made-to-measure products cannot be ordered again with one click."""
        values = super()._prepare_order_history()
        history = [
            {**group, 'lines': group['lines'].filtered(lambda line: not line.mtm_enabled)}
            for group in values.get('order_history', [])
        ]
        return {**values, 'order_history': [group for group in history if group['lines']]}
