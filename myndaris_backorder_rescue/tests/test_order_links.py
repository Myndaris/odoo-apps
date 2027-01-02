from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BackorderRescueCommon


@tagged('post_install', '-at_install')
class TestOrderLinks(BackorderRescueCommon):
    """Sales, purchases and kits: those apps are optional, so each test runs only if they are installed."""

    def _need(self, *fields):
        for field in fields:
            if field not in self.env['stock.move']._fields:
                self.skipTest("The app that adds %s is not installed" % field)

    def _sale(self, product, quantity):
        self._need('sale_line_id')
        product.invoice_policy = 'delivery'
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'warehouse_id': self.warehouse.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': quantity, 'price_unit': 10})],
        })
        order.action_confirm()
        return order

    def _purchase(self, product, quantity):
        self._need('purchase_line_id')
        order = self.env['purchase.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_qty': quantity, 'price_unit': 10})],
        })
        order.button_confirm()
        return order

    def test_sale(self):
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        self.assertEqual(order.order_line.qty_delivered, 6)
        recovery = self._recover(picking)
        self.assertEqual(recovery.move_ids.sale_line_id, order.order_line)
        self.assertEqual(recovery.sale_id, order)
        self.assertIn(recovery, order.picking_ids)
        self.assertTrue(any(recovery.name in message.body for message in order.message_ids))
        self._finish(recovery)
        self.assertEqual(order.order_line.qty_delivered, 10)
        self.assertEqual(order.order_line.qty_to_invoice, 10)
        # Raising the order later plans only the difference
        order.order_line.product_uom_qty = 12
        new_picking = order.picking_ids - picking - recovery
        self.assertEqual(new_picking.move_ids.product_uom_qty, 2)

    def test_sale_worker(self):
        self._put_in_stock(self.desk, 10)
        picking = self._cut(self._sale(self.desk, 10).picking_ids, [6])
        self.assertEqual(self._recover(picking.with_user(self.user)).move_ids.product_uom_qty, 4)

    def test_sale_planned_again(self):
        """Odoo plans the cancelled quantity again when the order is raised: it must not be recovered too."""
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        order.order_line.product_uom_qty = 11
        self.assertEqual((order.picking_ids - picking).move_ids.product_uom_qty, 5)
        self.assertEqual(picking.backorder_rescue_state, 'nothing')
        with self.assertRaises(UserError):
            picking.action_backorder_rescue()

    def test_sale_lowered(self):
        """Odoo also plans again what is missing when the order is lowered, and never more than the order."""
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        order.order_line.product_uom_qty = 7
        self.assertEqual(sum((order.picking_ids - picking).move_ids.mapped('product_uom_qty')), 1)
        self.assertEqual(picking.backorder_rescue_state, 'nothing')

    def test_sale_lowered_after_the_recovery(self):
        """The list of what is left agrees with the status: the order does not need the rest any more."""
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        recovery = self._recover(picking)
        order.order_line.product_uom_qty = 8
        self.assertEqual(recovery.move_ids.product_uom_qty, 2)
        self.assertEqual(picking.backorder_rescue_state, 'recovered')
        self.assertFalse(self.env['stock.picking'].search([
            ('id', '=', picking.id), ('backorder_rescue_pending', '=', True)]))

    def test_sale_partly_needed(self):
        """Only what the order still needs is offered."""
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        order.order_line.product_uom_qty = 11
        new_picking = order.picking_ids - picking
        new_picking.move_ids.product_uom_qty = 3
        line = self._rescue(picking).line_ids
        self.assertEqual(line.missing_qty, 2)
        self.assertTrue(line.note)

    def test_sale_cancelled(self):
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        order.with_context(disable_cancel_warning=True).action_cancel()
        self.assertEqual(order.state, 'cancel')
        self.assertEqual(picking.backorder_rescue_state, 'nothing')
        with self.assertRaises(UserError):
            picking.action_backorder_rescue()

    def test_sale_in_two_steps(self):
        self.warehouse.delivery_steps = 'pick_ship'
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        pick = self._cut(order.picking_ids, [8])
        self._finish(self._recover(pick))
        ships = order.picking_ids.filtered(lambda picking: picking.location_dest_id == self.customers)
        self.assertEqual(sum(ships.move_ids.mapped('product_uom_qty')), 10)
        ship = ships[0]
        self._cut(ship, [1] * len(ship.move_ids))
        self.assertEqual(ship.backorder_rescue_state, 'pending')
        recovery = self._recover(ship)
        self.assertEqual(recovery.state, 'assigned')
        for picking in ships - ship | recovery:
            self._finish(picking)
        self.assertEqual(order.order_line.qty_delivered, 10)

    def test_customer_return(self):
        """A return that was cut can be recovered even if the order has everything planned."""
        self._put_in_stock(self.desk, 10)
        order = self._sale(self.desk, 10)
        self._finish(order.picking_ids)
        returned = order.picking_ids.move_ids.copy({
            'picking_id': self._transfer('receipt', []).id,
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.customers.id,
            'location_dest_id': self.stock.id,
            'product_uom_qty': 5,
            'origin_returned_move_id': order.picking_ids.move_ids.id,
            'to_refund': True,
        }).picking_id
        returned.action_confirm()
        self._cut(returned, [3])
        self.assertEqual(order.order_line.qty_delivered, 7)
        recovery = self._recover(returned)
        self.assertEqual(recovery.move_ids.origin_returned_move_id, returned.move_ids.origin_returned_move_id)
        self._finish(recovery)
        self.assertEqual(order.order_line.qty_delivered, 5)

    def test_subcontracting_is_refused(self):
        self._need('is_subcontract')
        picking = self._cut(self._transfer('receipt', [(self.desk, 10), (self.lamp, 5)]), [6, 2])
        picking.move_ids[0].is_subcontract = True
        rescue = self._rescue(picking)
        self.assertEqual(rescue.line_ids.mapped('missing_qty'), [0, 3])
        self.assertIn("Subcontracted", rescue.line_ids[0].note)
        self.assertEqual(self._recover(picking).move_ids.product_id, self.lamp)

    def test_dropship(self):
        self._need('sale_line_id', 'purchase_line_id')
        route = self.env.ref('stock_dropshipping.route_drop_shipping', raise_if_not_found=False)
        if not route:
            self.skipTest("Dropshipping is not installed")
        self.desk.write({
            'route_ids': [(6, 0, route.ids)],
            'seller_ids': [(0, 0, {'partner_id': self.env['res.partner'].create({'name': "Maker"}).id, 'price': 5})],
        })
        order = self._sale(self.desk, 10)
        purchase = self.env['purchase.order'].search([('order_line.product_id', '=', self.desk.id)])
        purchase.button_confirm()
        picking = self._cut(purchase.picking_ids, [6])
        recovery = self._recover(picking)
        self.assertEqual(recovery.location_dest_id, self.customers)
        self._finish(recovery)
        self.assertEqual(order.order_line.qty_delivered, 10)
        self.assertEqual(purchase.order_line.qty_received, 10)

    def test_make_to_order(self):
        """Bought for a customer: the rest of the delivery waits for the receipt and gets what is recovered there."""
        self._need('sale_line_id', 'purchase_line_id')
        make_to_order = self.env.ref('stock.route_warehouse0_mto')
        make_to_order.write({'active': True, 'product_selectable': True})
        buy = self.env.ref('purchase_stock.route_warehouse0_buy')
        self.desk.write({
            'route_ids': [(6, 0, (make_to_order | buy).filtered('product_selectable').ids)],
            'seller_ids': [(0, 0, {'partner_id': self.env['res.partner'].create({'name': "Maker"}).id, 'price': 5})],
        })
        order = self._sale(self.desk, 10)
        purchase = self.env['purchase.order'].search([('order_line.product_id', '=', self.desk.id)])
        purchase.button_confirm()
        receipt, delivery = purchase.picking_ids, order.picking_ids
        self.assertEqual(receipt.move_ids.move_dest_ids, delivery.move_ids)
        self._cut(receipt, [6])
        self._confirmation(delivery, [6]).process()
        self._finish(self._recover(receipt))
        backorder = delivery.backorder_ids
        self.assertEqual(backorder.move_ids.quantity, 4)
        self._finish(backorder)
        self.assertEqual(order.order_line.qty_delivered, 10)
        self.assertEqual(purchase.order_line.qty_received, 10)

    def test_purchase(self):
        order = self._purchase(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        recovery = self._recover(picking)
        self.assertEqual(recovery.move_ids.purchase_line_id, order.order_line)
        self.assertIn(recovery, order.picking_ids)
        self.assertEqual(order.incoming_picking_count, 2)
        self.assertTrue(any(recovery.name in message.body for message in order.message_ids))
        self._finish(recovery)
        self.assertEqual(order.order_line.qty_received, 10)
        order.order_line.product_qty = 13
        new_picking = order.picking_ids - picking - recovery
        self.assertEqual(new_picking.move_ids.product_uom_qty, 3)

    def test_purchase_planned_again(self):
        order = self._purchase(self.desk, 10)
        picking = self._cut(order.picking_ids, [6])
        order.order_line.product_qty = 11
        self.assertEqual(picking.backorder_rescue_state, 'nothing')

    def test_sale_of_a_kit(self):
        self._need('sale_line_id', 'bom_line_id')
        kit = self.env['product.product'].create({'name': "Office set", 'is_storable': True})
        self.env['mrp.bom'].create({
            'product_tmpl_id': kit.product_tmpl_id.id,
            'type': 'phantom',
            'bom_line_ids': [
                (0, 0, {'product_id': self.desk.id, 'product_qty': 1}),
                (0, 0, {'product_id': self.lamp.id, 'product_qty': 2}),
            ],
        })
        self._put_in_stock(self.desk, 10)
        self._put_in_stock(self.lamp, 20)
        order = self._sale(kit, 5)
        picking = order.picking_ids
        self.assertEqual(picking.move_ids.product_id, self.desk | self.lamp)
        self._cut(picking, [5, 4])
        self.assertEqual(order.order_line.qty_delivered, 2)
        recovery = self._recover(picking)
        self.assertEqual(recovery.move_ids.product_id, self.lamp)
        self.assertEqual(recovery.move_ids.product_uom_qty, 6)
        self.assertTrue(recovery.move_ids.bom_line_id)
        self.assertEqual(picking.backorder_rescue_state, 'recovered')
        self._finish(recovery)
        self.assertEqual(order.order_line.qty_delivered, 5)
