from odoo.tests import tagged

from .common import BackorderRescueCommon


@tagged('post_install', '-at_install')
class TestRoutes(BackorderRescueCommon):

    def _ask_for(self, product, quantity):
        """Ask the warehouse for a delivery, as a sales order does. Returns the first step."""
        before = self.env['stock.move'].search([('product_id', '=', product.id)])
        group = self.env['procurement.group']
        group.run([group.Procurement(
            product, quantity, product.uom_id, self.customers, product.name, "Test", self.env.company,
            {'warehouse_id': self.warehouse})])
        return (self.env['stock.move'].search([('product_id', '=', product.id)]) - before).picking_id

    def _next(self, picking):
        return picking.move_ids.move_dest_ids.picking_id

    def test_pick_then_ship(self):
        """The first step of a delivery is cut: the recovered quantity also goes through the second one."""
        self.warehouse.delivery_steps = 'pick_ship'
        self._put_in_stock(self.desk, 10)
        pick = self._cut(self._ask_for(self.desk, 10), [6])
        ship = self._next(pick)
        self.assertEqual(ship.move_ids.product_uom_qty, 6)
        recovery = self._recover(pick)
        self.assertEqual(recovery.location_dest_id, pick.location_dest_id)
        self.assertEqual(recovery.state, 'assigned')
        self._finish(recovery)
        shipped = self._next(recovery)
        self.assertEqual(shipped.location_dest_id, self.customers)
        self._finish(shipped)
        for other in ship - shipped:
            self._finish(other)
        delivered = self.env['stock.move'].search([
            ('product_id', '=', self.desk.id), ('location_dest_id', '=', self.customers.id), ('state', '=', 'done')])
        self.assertEqual(sum(delivered.mapped('quantity')), 10)
        self.assertEqual(self.desk.qty_available, 0)

    def test_last_step(self):
        """The second step is cut: the same goods that were picked are reserved again."""
        self.warehouse.delivery_steps = 'pick_ship'
        self.desk.tracking = 'lot'
        lot, other_lot = self.env['stock.lot'].create([
            {'name': "A", 'product_id': self.desk.id}, {'name': "B", 'product_id': self.desk.id}])
        self._put_in_stock(self.desk, 10, lot=lot)
        pick = self._ask_for(self.desk, 10)
        self._finish(pick)
        self._put_in_stock(self.desk, 10, location=self.warehouse.wh_output_stock_loc_id, lot=other_lot)
        ship = self._cut(self._next(pick), [4])
        recovery = self._recover(ship)
        self.assertEqual(recovery.move_ids.move_orig_ids, pick.move_ids)
        self.assertEqual(recovery.move_ids.move_line_ids.lot_id, lot)
        self.assertEqual(recovery.state, 'assigned')
        self._finish(recovery)

    def test_last_step_line_not_done(self):
        """The line that was not done at all lost its link with the first step: it is taken from the output area."""
        self.warehouse.delivery_steps = 'pick_ship'
        self._put_in_stock(self.desk, 5)
        self._put_in_stock(self.lamp, 5)
        pick = self._ask_for(self.desk, 5)
        self._finish(pick)
        ship = self._next(pick)
        self.env['stock.move'].create({
            'name': "Lamp", 'product_id': self.lamp.id, 'product_uom_qty': 1, 'product_uom': self.units.id, 'picking_id': ship.id,
            'location_id': ship.location_id.id, 'location_dest_id': ship.location_dest_id.id})
        self._put_in_stock(self.lamp, 1, location=ship.location_id)
        ship.action_confirm()
        self._cut(ship, [0, 1])
        recovery = self._recover(ship)
        self.assertEqual(recovery.move_ids.product_id, self.desk)
        self.assertEqual(recovery.move_ids.location_id, self.warehouse.wh_output_stock_loc_id)
        self.assertEqual(recovery.state, 'assigned')

    def test_receipt_in_two_steps(self):
        """The recovered receipt needs its own storage step: the first one is already complete."""
        self.warehouse.reception_steps = 'two_steps'
        receipt = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.suppliers.id,
            'location_dest_id': self.warehouse.wh_input_stock_loc_id.id,
            'move_ids': [(0, 0, {
                'name': "Desk", 'product_id': self.desk.id, 'product_uom_qty': 10, 'product_uom': self.units.id,
                'location_id': self.suppliers.id, 'location_dest_id': self.warehouse.wh_input_stock_loc_id.id})],
        })
        receipt.action_confirm()
        self._cut(receipt, [6])
        storage = self._next(receipt)
        self.assertEqual(storage.move_ids.product_uom_qty, 6)
        recovery = self._recover(receipt)
        self.assertFalse(recovery.move_ids.move_dest_ids)
        self._finish(recovery)
        moves = (receipt | recovery).move_ids.move_dest_ids
        self.assertEqual(sum(moves.mapped('product_uom_qty')), 10)
        self.assertEqual(moves.location_dest_id, self.stock)

    def test_waiting_delivery(self):
        """A delivery that waits for this receipt gets the recovered quantity."""
        receipt = self._transfer('receipt', [(self.desk, 10)])
        delivery = self._transfer('delivery', [(self.desk, 10)])
        delivery.move_ids.write({'move_orig_ids': [(4, receipt.move_ids.id)], 'procure_method': 'make_to_order'})
        self._cut(receipt, [6])
        self.assertEqual(delivery.move_ids.quantity, 6)
        recovery = self._recover(receipt)
        self.assertEqual(recovery.move_ids.move_dest_ids, delivery.move_ids)
        self._finish(recovery)
        self.assertEqual(delivery.move_ids.quantity, 10)
        self.assertEqual(delivery.state, 'assigned')

    def test_waiting_delivery_already_split(self):
        """What arrived was delivered and the rest waits in a normal backorder: it gets the recovered quantity."""
        receipt = self._transfer('receipt', [(self.desk, 10)])
        delivery = self._transfer('delivery', [(self.desk, 10)])
        delivery.move_ids.write({'move_orig_ids': [(4, receipt.move_ids.id)], 'procure_method': 'make_to_order'})
        self._cut(receipt, [6])
        self._confirmation(delivery, [6]).process()
        backorder = delivery.backorder_ids
        self.assertEqual(backorder.move_ids.product_uom_qty, 4)
        # Goods sent back to the supplier do not wait for the recovered ones
        returned = self._transfer('delivery', [(self.desk, 1)])
        returned.move_ids.write({
            'move_orig_ids': [(4, receipt.move_ids.id)], 'origin_returned_move_id': receipt.move_ids.id})
        recovery = self._recover(receipt)
        self.assertEqual(recovery.move_ids.move_dest_ids, backorder.move_ids)
        self._finish(recovery)
        self.assertEqual(backorder.move_ids.quantity, 4)
        self.assertEqual(backorder.state, 'assigned')

    def test_both_ends_of_a_chain(self):
        """The receipt brought only what was delivered: the delivery is recovered first and waits for the stock."""
        receipt = self._transfer('receipt', [(self.desk, 10)])
        delivery = self._transfer('delivery', [(self.desk, 10)])
        delivery.move_ids.write({'move_orig_ids': [(4, receipt.move_ids.id)], 'procure_method': 'make_to_order'})
        self._cut(receipt, [6])
        self._cut(delivery, [6])
        second_delivery = self._recover(delivery)
        self.assertEqual(second_delivery.state, 'confirmed')
        self.assertEqual(second_delivery.move_ids.procure_method, 'make_to_stock')
        self._finish(self._recover(receipt))
        second_delivery.action_assign()
        self.assertEqual(second_delivery.state, 'assigned')
