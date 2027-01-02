from odoo import fields, models
from odoo.tools import float_compare, float_round


class StockMove(models.Model):
    _inherit = 'stock.move'

    backorder_rescue_origin_id = fields.Many2one(
        'stock.move', "Recovered From", copy=False, readonly=True, index='btree_not_null',
        help="Operation whose cancelled quantity is recovered by this one.")
    backorder_rescue_move_ids = fields.One2many(
        'stock.move', 'backorder_rescue_origin_id', "Recovered In", readonly=True)

    def _prepare_move_split_vals(self, qty):
        # The backorder of a recovered transfer is still part of the recovery
        vals = super()._prepare_move_split_vals(qty)
        vals['backorder_rescue_origin_id'] = self.backorder_rescue_origin_id.id
        return vals

    def _backorder_rescue_cancelled_qty(self):
        """Part of the demand that was neither done nor left for later when the transfer was validated."""
        self.ensure_one()
        if self.picking_id.state != 'done' or self.state not in ('done', 'cancel'):
            return 0.0
        done = self.quantity if self.state == 'done' else 0.0
        return max(float_round(self.product_uom_qty - done, precision_rounding=self.product_uom.rounding), 0.0)

    def _backorder_rescue_recovered_qty(self):
        """Quantity already placed in other transfers, in the unit of this move.

        What is cut again when validating one of those transfers is recovered from there, not from here.
        """
        self.ensure_one()
        moves = self.backorder_rescue_move_ids.filtered(lambda m: m.state != 'cancel' or m.picking_id.state == 'done')
        return sum(
            move.product_uom._compute_quantity(move.product_uom_qty, self.product_uom, round=False) for move in moves)

    def _backorder_rescue_orders(self):
        """Sales and purchase orders of the moves. Those fields exist only if the apps are installed."""
        return [
            order
            for name in ('sale_line_id', 'purchase_line_id') if name in self._fields
            for order in self[name].order_id
        ]

    def _backorder_rescue_refusal(self):
        """Reason why this move can never be recovered, or False."""
        self.ensure_one()
        if 'is_subcontract' in self._fields and self.is_subcontract:
            return self.env._("Subcontracted products are not supported. Add the quantity to the purchase order.")
        for order in self._backorder_rescue_orders():
            if order.state == 'cancel':
                return self.env._("The order %s is cancelled.", order.display_name)
        return False

    def _backorder_rescue_order_rooms(self):
        """What each order line still needs and no transfer covers, in the unit of the product.

        Changing the quantity of an order makes Odoo plan again what was cancelled, so it must not be recovered twice.
        Moves without an order, returns and the middle steps of a route have no limit of this kind.

        :return: list of (order line, quantity)
        """
        self.ensure_one()
        rooms = []
        if self.origin_returned_move_id:
            return rooms
        product, unit = self.product_id, self.product_id.uom_id
        purchase_line = self.purchase_line_id if 'purchase_line_id' in self._fields else None
        if 'sale_line_id' in self._fields and self.sale_line_id:
            line = self.sale_line_id
            ordered = line.product_uom._compute_quantity(line.product_uom_qty, unit, round=False)
            first_move = line.move_ids.filtered(lambda m: m.warehouse_id == self.warehouse_id).sorted('id')[:1]
            is_first_step = self.rule_id == first_move.rule_id
            if line.product_id == product:
                # The first step of the route and the delivery to the customer are counted separately
                steps = [step for step, applies in (
                    (False, is_first_step), (True, self.location_dest_id._is_outgoing())) if applies]
                for strict in steps:
                    outgoing, incoming = line._get_outgoing_incoming_moves(strict=strict)
                    planned = outgoing._backorder_rescue_planned_qty(unit) - incoming._backorder_rescue_planned_qty(unit)
                    rooms.append((line, ordered - planned))
            elif is_first_step and not purchase_line:
                # Component of a kit: the order counts complete kits, so it only tells when nothing else is needed
                planned = line._get_qty_procurement(previous_product_uom_qty=False)
                if float_compare(planned, line.product_uom_qty, precision_rounding=line.product_uom.rounding) >= 0:
                    rooms.append((line, 0.0))
        if purchase_line and purchase_line.product_id == product:
            ordered = purchase_line.product_uom._compute_quantity(purchase_line.product_qty, unit, round=False)
            planned = purchase_line.product_uom._compute_quantity(
                purchase_line._get_qty_procurement(), unit, round=False)
            rooms.append((purchase_line, ordered - planned))
        return rooms

    def _backorder_rescue_planned_qty(self, uom):
        return sum(
            move.product_uom._compute_quantity(
                move.quantity if move.state == 'done' else move.product_uom_qty, uom, round=False)
            for move in self if move.state != 'cancel')

    def _backorder_rescue_is_waiting(self):
        """Whether this next operation of a route still needs more goods than the previous ones bring.

        Several operations can share what was brought, such as a delivery and its own backorder. Sending the goods back
        is not a step of the route.
        """
        self.ensure_one()
        if self.state in ('done', 'cancel') or self.origin_returned_move_id:
            return False
        unit = self.product_uom
        sharing = self.move_orig_ids.move_dest_ids.filtered(lambda m: not m.origin_returned_move_id)
        return float_compare(
            sharing._backorder_rescue_planned_qty(unit), self.move_orig_ids._backorder_rescue_planned_qty(unit),
            precision_rounding=unit.rounding) > 0

    def _backorder_rescue_chain_vals(self, quantity):
        """Links with the previous and the next operations of a route, only while they have something to do there.

        The previous ones are kept if they brought enough and nobody else took it: the same lots and packages are then
        reserved. Otherwise the goods are taken from the stock of the source location, as any other transfer does.
        The next ones are kept if they are still waiting for goods: if not, Odoo creates a new step when this one is done.
        """
        self.ensure_one()
        origins = self.move_orig_ids.filtered(lambda m: m.state != 'cancel')
        brought = origins._backorder_rescue_planned_qty(self.product_uom)
        taken = origins.move_dest_ids._backorder_rescue_planned_qty(self.product_uom)
        if not origins or float_compare(brought - taken, quantity, precision_rounding=self.product_uom.rounding) < 0:
            origins = self.browse()
        next_moves = self.move_dest_ids.filtered(lambda m: m._backorder_rescue_is_waiting())
        return {
            'move_orig_ids': [(6, 0, origins.ids)],
            'move_dest_ids': [(6, 0, next_moves.ids)],
            'procure_method': self.procure_method if origins else 'make_to_stock',
        }
