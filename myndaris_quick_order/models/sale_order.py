import math

from odoo import _, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _myndaris_quick_order_get_price(self, product, uom, quantity):
        """ Return the prices of a product as the cart shows them, or nothing if the shop does not sell it online.

        The line only lives in the memory: it is never saved.
        """
        self.ensure_one()
        line = self.env['sale.order.line'].new({
            'order_id': self, 'product_id': product.id, 'product_uom_id': uom.id, 'product_uom_qty': quantity,
            'analytic_distribution': False})
        try:
            line._check_validity()
        except UserError:
            return False
        amount = line._get_cart_display_price()
        unit = line._get_displayed_unit_price()
        if line.discount:
            return {'amount': amount, 'unit': amount / quantity, 'list': unit}
        return {'amount': amount, 'unit': unit, 'list': False}

    def _myndaris_quick_order_get_allowed(self, product, uom, quantity):
        """ Return how many units can be added to those that are already in the cart. """
        self.ensure_one()
        line = self.env['sale.order.line']
        if product in self.order_line.product_id:
            line = self._cart_find_product_line(product.id, uom_id=uom.id)[:1]
        allowed, _warning = self._verify_updated_quantity(
            line, product.id, line.product_uom_qty + quantity, uom_id=uom.id)
        return math.floor(allowed - line.product_uom_qty)

    def _myndaris_quick_order_add(self, lines):
        """ Add many products to the cart with a single calculation of the order.

        :param list lines: tuples with the product, the unit and the quantity
        :return: the quantity added for each line, or None if the shop refuses the product
        """
        self.ensure_one()
        self._check_not_partially_paid()
        order = self.with_company(self.company_id).with_context(skip_cart_verification=True)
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
        # Delivery price, rewards and number of products of the cart.
        self._verify_cart_after_update()
        return added

    def _myndaris_quick_order_add_together(self, lines):
        added = [0] * len(lines)
        waiting = list(enumerate(lines))
        while waiting:
            # The same product in another unit waits for the next turn, because both share the stock.
            values_list, later, seen = [], [], set()
            in_cart = self.order_line.product_id
            for index, (product, uom, quantity) in waiting:
                if product.id in seen:
                    later.append((index, (product, uom, quantity)))
                    continue
                seen.add(product.id)
                if product in in_cart and (line := self._cart_find_product_line(product.id, uom_id=uom.id)[:1]):
                    values = self._cart_update_line_quantity(line.id, line.product_uom_qty + quantity)
                    added[index] = values['added_qty']
                    continue
                quantity, _warning = self._verify_updated_quantity(
                    self.env['sale.order.line'], product.id, quantity, uom_id=uom.id)
                if quantity <= 0:
                    continue
                values = self._prepare_order_line_values(product.id, quantity, uom.id)
                if values['product_id'] != product.id:
                    raise UserError(_("This product cannot be ordered online. See its page."))
                values_list.append(values)
                added[index] = quantity
            for line in self.env['sale.order.line'].create(values_list):
                line._check_validity()
            waiting = later
        return added


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _myndaris_quick_order_get_unit_quantity(self, units):
        """ Return the unit and the quantity of a past line, in one of the units that the shop sells now. """
        self.ensure_one()
        if self.product_uom_id in units:
            return self.product_uom_id, self.product_uom_qty
        return units[:1], self.product_uom_id._compute_quantity(self.product_uom_qty, units[:1])
