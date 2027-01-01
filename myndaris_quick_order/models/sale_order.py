import math

from odoo import _, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _myndaris_quick_order_get_price(self, product, quantity):
        """ Return the prices of a product as the cart shows them, or nothing if the shop does not sell it online.

        The line only lives in the memory: it is never saved.
        """
        self.ensure_one()
        line = self.env['sale.order.line'].new({
            'order_id': self, 'product_id': product.id, 'product_uom_qty': quantity, 'analytic_distribution': False})
        if line._myndaris_quick_order_is_refused():
            return False
        amount = line._get_cart_display_price()
        unit = line._get_displayed_unit_price()
        if line.discount:
            return {'amount': amount, 'unit': amount / quantity, 'list': unit}
        return {'amount': amount, 'unit': unit, 'list': False}

    def _myndaris_quick_order_get_allowed(self, product, quantity):
        """ Return how many units can be added to those that are already in the cart. """
        self.ensure_one()
        line = self.env['sale.order.line']
        if product in self.order_line.product_id:
            line = self._cart_find_product_line(product.id)[:1]
        allowed, _warning = self._verify_updated_quantity(line, product.id, line.product_uom_qty + quantity)
        return math.floor(allowed - line.product_uom_qty)

    def _myndaris_quick_order_add(self, lines):
        """ Add many products to the cart with a single calculation of the order.

        :param list lines: tuples with the product and the quantity
        :return: the quantity added for each line, or None if the shop refuses the product
        """
        self.ensure_one()
        order = self.with_company(self.company_id)
        try:
            with self.env.cr.savepoint():
                added = order._myndaris_quick_order_add_together(lines)
        except UserError:
            # One of them is refused. Add them one by one, so that it does not stop the others.
            added = []
            for line in lines:
                try:
                    with self.env.cr.savepoint():
                        added += order._myndaris_quick_order_add_together([line])
                except UserError:
                    added.append(None)
        products = [product.id for (product, _quantity), quantity in zip(lines, added, strict=True) if quantity]
        if line := self.order_line.filtered(lambda line: line.product_id.id in products)[-1:]:
            # The same quantity again: the shop works out the delivery price and the rewards of the whole cart.
            self._cart_update(product_id=line.product_id.id, line_id=line.id, set_qty=line.product_uom_qty)
        return added

    def _myndaris_quick_order_add_together(self, lines):
        added = []
        values_list = []
        in_cart = self.order_line.product_id
        for product, quantity in lines:
            line = self._cart_find_product_line(product.id)[:1] if product in in_cart else self.order_line.browse()
            total, _warning = self._verify_updated_quantity(line, product.id, line.product_uom_qty + quantity)
            added.append(max(total - line.product_uom_qty, 0))
            if not added[-1]:
                continue
            if line:
                self._update_cart_line_values(line, self._prepare_order_line_update_values(line, total))
                continue
            values = self._prepare_order_line_values(product.id, total)
            if values['product_id'] != product.id:
                raise UserError(_("This product cannot be ordered online. See its page."))
            values_list.append(values)
        new_lines = self.env['sale.order.line'].create(values_list)
        if any(line._myndaris_quick_order_is_refused() for line in new_lines):
            raise UserError(_("This product cannot be ordered online. See its page."))
        return added


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _myndaris_quick_order_is_refused(self):
        """ Return whether the shop does not sell the product because it has no price. """
        self.ensure_one()
        return (
            self.price_unit == 0 and self.order_id.website_id.prevent_zero_price_sale
            and self.product_id.service_tracking not in self.env[
                'product.template']._get_product_types_allow_zero_price()
        )
