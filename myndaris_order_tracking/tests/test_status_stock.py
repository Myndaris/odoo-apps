from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .common import TrackingCase


@tagged('post_install', '-at_install')
class TestTrackingStatusStock(TrackingCase):
    """ Orders with the Inventory app. They are skipped if it is not installed. """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'picking_ids' not in cls.env['sale.order']._fields:
            cls.skipTest(cls, "The Inventory app is not installed.")

    def validate(self, transfer, quantities=None, backorder=True):
        """ Validate a transfer; the products that are left go in another one, or are not sent. """
        for move in transfer.move_ids:
            move.quantity = (quantities or {}).get(move.product_id, 0 if quantities else move.product_uom_qty)
            move.picked = bool(move.quantity)
        if not backorder:
            transfer = transfer.with_context(picking_ids_not_to_backorder=transfer.ids)
        transfer.with_context(skip_backorder=True, skip_sms=True).button_validate()
        self.assertEqual(transfer.state, 'done')

    def give_back(self, transfer, quantities=None):
        """ Return products of a transfer done. """
        wizard = self.env['stock.return.picking'].with_context(
            active_id=transfer.id, active_ids=transfer.ids, active_model='stock.picking').create({})
        for line in wizard.product_return_moves:
            line.quantity = (quantities or {}).get(line.product_id, 0 if quantities else line.move_id.quantity)
        returned = wizard._create_return()
        self.validate(returned)

    def test_from_the_warehouse_to_the_customer(self):
        transfer = self.order.picking_ids
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "In preparation")
        self.assertEqual(len(tracking['shipments']), 1)
        self.validate(transfer)
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "On its way")
        self.assertEqual(tracking['shipments'][0]['label'], "On its way")
        self.assertTrue(tracking['shipments'][0]['date'])
        self.assertEqual(
            [(line['name'], line['quantity']) for line in tracking['shipments'][0]['lines']],
            [("Oak Chair", "2"), ("Desk Lamp", "1")])
        self.assertEqual(self.get_tracking(delivery_means='delivered')['title'], "Delivered")

    def test_two_shipments(self):
        self.validate(self.order.picking_ids, {self.chair: 2})
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "Partly on its way")
        self.assertEqual(
            [(item['title'], item['label']) for item in tracking['shipments']],
            [("Shipment 1 of 2", "On its way"), ("Shipment 2 of 2", "In preparation")])
        self.assertEqual([line['name'] for line in tracking['shipments'][1]['lines']], ["Desk Lamp"])
        self.validate(self.order.picking_ids.filtered(lambda transfer: transfer.state != 'done'))
        self.assertEqual(self.get_tracking()['title'], "On its way")

    def test_products_that_will_not_be_sent(self):
        """ Without a backorder, nothing is promised about the products that are left. """
        for quantities, sent in (
            ({self.chair: 2}, [("Oak Chair", "2")]),
            ({self.chair: 1, self.lamp: 1}, [("Oak Chair", "1"), ("Desk Lamp", "1")]),
        ):
            with self.subTest(sent=sent):
                order = self.make_order()
                self.validate(order.picking_ids, quantities, backorder=False)
                tracking = self.get_tracking(order)
                self.assertEqual(tracking['title'], "On its way")
                self.assertIn("will not be delivered", tracking['notices'][0])
                self.assertEqual(
                    [[(line['name'], line['quantity']) for line in item['lines']] for item in tracking['shipments']],
                    [sent])

    def test_second_delivery_cancelled(self):
        self.validate(self.order.picking_ids, {self.chair: 2})
        self.order.picking_ids.filtered(lambda transfer: transfer.state != 'done').action_cancel()
        tracking = self.get_tracking()
        self.assertEqual((tracking['title'], len(tracking['shipments'])), ("On its way", 1))
        self.assertIn("will not be delivered", tracking['notices'][0])

    def test_product_without_a_transfer_yet(self):
        """ For example, one that the supplier sends and has not been ordered yet. """
        self.validate(self.order.picking_ids)
        self.order.picking_ids.move_ids.filtered(lambda move: move.product_id == self.lamp).sale_line_id = False
        self.order.order_line.filtered(lambda line: line.product_id == self.lamp).qty_delivered = 0
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "Partly on its way")
        self.assertEqual(tracking['shipments'][-1]['label'], "Pending")
        self.assertFalse(tracking['notices'])

    def test_promised_day_after_it_left(self):
        self.validate(self.order.picking_ids)
        now = fields.Datetime.now()
        self.order.picking_ids.date_done = now - timedelta(days=2)
        self.order.commitment_date = now - timedelta(days=1)
        self.assertFalse(self.get_tracking()['notices'])
        self.order.picking_ids.date_done = now - timedelta(days=8)
        self.order.commitment_date = now - timedelta(days=3)
        self.assertIn("If you do not have it yet", self.get_tracking()['notices'][0])

    def test_returned(self):
        transfer = self.order.picking_ids
        self.validate(transfer)
        transfer.date_done = fields.Datetime.now() - timedelta(days=10)
        self.give_back(transfer, {self.lamp: 1})
        tracking = self.get_tracking()
        self.assertEqual((tracking['status'], tracking['title']), ('open', "Delivered"), "It arrived: it came back")
        self.assertEqual(tracking['shipments'][0]['label'], "Delivered")
        self.assertEqual(len(tracking['notices']), 1)
        self.assertIn("you returned", tracking['notices'][0])
        self.give_back(transfer, {self.chair: 2})
        tracking = self.get_tracking()
        self.assertEqual((tracking['status'], tracking['steps']), ('returned', []))

    def test_delivery_cancelled(self):
        self.order.picking_ids.action_cancel()
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "Confirmed")
        self.assertIn("has been cancelled", tracking['notices'][0])

    def test_two_steps_and_collection(self):
        """ The products are ready to collect when the warehouse has prepared them, not when they are reserved. """
        self.env['stock.warehouse'].search([('company_id', '=', self.company.id)]).delivery_steps = 'pick_ship'
        carrier = self.env['delivery.carrier'].create({
            'name': "Collect it", 'product_id': self.service.id, 'myndaris_tracking_pickup': True})
        order = self.make_order(carrier_id=carrier.id)
        self.assertNotEqual(self.get_tracking(order)['title'], "Ready to collect")
        pick = order.picking_ids.filtered(lambda transfer: transfer.location_dest_id.usage != 'customer')
        self.assertTrue(pick)
        self.validate(pick)
        tracking = self.get_tracking(order)
        self.assertEqual(tracking['title'], "Ready to collect")
        self.assertEqual(len(tracking['shipments']), 1, "The work inside the warehouse is not a shipment")
        self.validate(order.picking_ids.filtered(lambda transfer: transfer.location_dest_id.usage == 'customer'))
        self.assertEqual(self.get_tracking(order)['title'], "Collected")

    def test_sent_by_the_supplier(self):
        supplier = self.env['stock.location'].search([('usage', '=', 'supplier')], limit=1)
        transfer = self.order.picking_ids
        transfer.location_id = supplier
        self.assertTrue(self.get_tracking()['shipments'][0]['is_dropship'])

    def test_carrier_parcels(self):
        transfer = self.order.picking_ids
        if 'carrier_tracking_ref' not in transfer._fields:
            self.skipTest("The delivery methods are not connected with the Inventory app.")
        transfer.carrier_id = self.env['delivery.carrier'].create({
            'name': "Courier", 'product_id': self.service.id,
            'tracking_url': "https://courier.example.com/<shipmenttrackingnumber>"})
        transfer.carrier_tracking_ref = "XY789"
        shipment = self.get_tracking()['shipments'][0]
        self.assertEqual(shipment['carrier'], "Courier")
        self.assertEqual(shipment['parcels'], [{'number': "XY789", 'url': "https://courier.example.com/XY789"}])

    def test_marked_ahead_of_the_warehouse(self):
        self.order._mark_myndaris_tracking_step(self.step('delivered'), fields.Datetime.now())
        tracking = self.get_tracking()
        self.assertEqual((tracking['title'], tracking['shipments'][0]['label']), ("Delivered", "Delivered"))

    def test_button_in_the_shipping_email(self):
        self.company.stock_mail_confirmation_template_id = template = self.env.ref(
            'stock.mail_template_data_delivery_confirmation')
        transfer = self.order.picking_ids
        body = template._generate_template(transfer.ids, ['body_html'])[transfer.id]['body_html']
        self.assertIn(self.order.myndaris_tracking_url, body)
