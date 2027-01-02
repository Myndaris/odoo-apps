from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import BackorderRescueCommon


@tagged('post_install', '-at_install')
class TestPrevention(BackorderRescueCommon):

    def test_standard_behaviour(self):
        picking = self._transfer('receipt', [(self.desk, 10)])
        confirmation = self._confirmation(picking, [6])
        self.assertFalse(confirmation.backorder_rescue_hide)
        confirmation.process_cancel_backorder()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.backorder_rescue_reason)

    def test_hidden_button(self):
        self.warehouse.in_type_id.backorder_rescue_policy = 'never'
        picking = self._transfer('receipt', [(self.desk, 10)])
        confirmation = self._confirmation(picking, [6])
        self.assertTrue(confirmation.backorder_rescue_hide)
        with self.assertRaises(UserError):
            confirmation.process_cancel_backorder()
        self.assertNotEqual(picking.state, 'done')
        confirmation.process()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.backorder_ids.move_ids.product_uom_qty, 4)

    def test_reason(self):
        self.warehouse.in_type_id.backorder_rescue_policy = 'reason'
        picking = self._transfer('receipt', [(self.desk, 10), (self.lamp, 2)])
        confirmation = self._confirmation(picking, [6, 2])
        action = confirmation.process_cancel_backorder()
        self.assertEqual(action['res_id'], confirmation.id)
        self.assertNotEqual(picking.state, 'done')
        self.assertIn("Desk: 4 Units", confirmation.backorder_rescue_cut)
        self.assertNotIn("Lamp", confirmation.backorder_rescue_cut)
        confirmation.backorder_rescue_reason = "  "
        with self.assertRaises(UserError):
            confirmation.action_backorder_rescue_confirm()
        with Form(confirmation, view='myndaris_backorder_rescue.stock_backorder_confirmation_view_form_reason') as form:
            form.backorder_rescue_reason = "Discontinued <b>model</b>"
        confirmation.action_backorder_rescue_confirm()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.backorder_ids)
        self.assertEqual(picking.backorder_rescue_reason, "Discontinued <b>model</b>")
        self.assertEqual(picking.backorder_rescue_state, 'final')
        body = picking.message_ids.filtered(lambda message: "Reason:" in message.body).body
        self.assertIn("Discontinued &lt;b&gt;model&lt;/b&gt;", body)
        self.assertIn("Desk: 4 Units", body)
        self.assertEqual(self._recover(picking).move_ids.product_uom_qty, 4)

    def _two_transfers(self):
        """Validate two half-done transfers at once: Odoo then shows a list with a switch for each one."""
        pickings = self._transfer('receipt', [(self.desk, 10)]) | self._transfer('receipt', [(self.lamp, 10)])
        pickings.move_ids.quantity = 6
        pickings.move_ids.picked = True
        action = pickings.button_validate()
        return pickings, self.env['stock.backorder.confirmation'].with_context(**action['context']).create({'show_transfers': True})

    def test_several_transfers_hidden(self):
        self.warehouse.in_type_id.backorder_rescue_policy = 'never'
        pickings, confirmation = self._two_transfers()
        confirmation.backorder_confirmation_line_ids[0].to_backorder = False
        with self.assertRaises(UserError):
            confirmation.process()
        confirmation.backorder_confirmation_line_ids.to_backorder = True
        confirmation.process()
        self.assertEqual(len(pickings.backorder_ids), 2)

    def test_several_transfers_with_reason(self):
        self.warehouse.in_type_id.backorder_rescue_policy = 'reason'
        pickings, confirmation = self._two_transfers()
        line = confirmation.backorder_confirmation_line_ids[0]
        line.to_backorder = False
        self.assertEqual(confirmation.process()['res_id'], confirmation.id)
        self.assertIn("4 Units", confirmation.backorder_rescue_cut)
        confirmation.backorder_rescue_reason = "Closed for the season"
        confirmation.action_backorder_rescue_confirm()
        self.assertEqual(set(pickings.mapped('state')), {'done'})
        self.assertEqual(line.picking_id.backorder_rescue_reason, "Closed for the season")
        other = pickings - line.picking_id
        self.assertFalse(other.backorder_rescue_reason)
        self.assertEqual(other.backorder_ids.move_ids.product_uom_qty, 4)
