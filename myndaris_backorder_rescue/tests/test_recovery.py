from datetime import datetime

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .common import BackorderRescueCommon


@tagged('post_install', '-at_install')
class TestRecovery(BackorderRescueCommon):

    def test_receipt(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10), (self.lamp, 3)]), [6, 0])
        self.assertEqual(picking.backorder_rescue_state, 'pending')
        self.assertEqual(picking.backorder_rescue_summary, "Desk (4 Units), Lamp (3 Units)")
        rescue = self._rescue(picking)
        self.assertEqual(
            [(line.product_id, line.demand_qty, line.done_qty, line.missing_qty, line.quantity) for line in rescue.line_ids],
            [(self.desk, 10, 6, 4, 4), (self.lamp, 3, 0, 3, 3)])
        rescue.scheduled_date = datetime(2030, 5, 17, 9, 0)
        recovery = self.env['stock.picking'].browse(rescue.action_recover()['res_id'])

        self.assertNotEqual(recovery, picking)
        self.assertEqual(recovery.backorder_id, picking)
        self.assertEqual(recovery.state, 'assigned')
        self.assertEqual(recovery.partner_id, picking.partner_id)
        self.assertEqual(recovery.origin, picking.origin)
        self.assertEqual(recovery.scheduled_date, datetime(2030, 5, 17, 9, 0))
        self.assertEqual(recovery.move_ids.mapped('product_uom_qty'), [4, 3])
        self.assertEqual(recovery.move_ids.backorder_rescue_origin_id, picking.move_ids)
        self.assertEqual(picking.backorder_rescue_state, 'recovered')
        self.assertEqual(picking.backorder_rescue_picking_count, 1)
        self.assertIn(recovery.name, picking.message_ids[0].body)
        self.assertIn("Lamp: 3 Units", picking.message_ids[0].body)
        self.assertTrue(any(picking.name in message.body and "Desk: 4 Units" in message.body for message in recovery.message_ids))
        self._finish(recovery)
        self.assertEqual(self.desk.qty_available, 10)
        self.assertEqual(self.lamp.qty_available, 3)

    def test_nothing_to_recover(self):
        picking = self._transfer('receipt', [(self.desk, 10)])
        self.assertFalse(picking.backorder_rescue_state)
        confirmation = self._confirmation(picking, [6])
        confirmation.process()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.backorder_rescue_state)
        with self.assertRaises(UserError):
            picking.action_backorder_rescue()

    def test_forecast(self):
        self._put_in_stock(self.desk, 20)
        picking = self._cut(self._transfer('delivery', [(self.desk, 10)]), [6])
        self.assertEqual(self.desk.virtual_available, 14)
        recovery = self._recover(picking)
        self.desk.invalidate_recordset()
        self.assertEqual(recovery.state, 'assigned')
        self.assertEqual(self.desk.virtual_available, 10)

    def test_no_double_recovery(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        first, second = self._rescue(picking), self._rescue(picking)
        first.action_recover()
        with self.assertRaises(UserError):
            second.action_recover()
        with self.assertRaises(UserError):
            picking.action_backorder_rescue()

    def test_recover_in_two_steps(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        self._recover(picking, [1])
        self.assertEqual(picking.backorder_rescue_state, 'pending')
        line = self._rescue(picking).line_ids
        self.assertEqual((line.recovered_qty, line.missing_qty), (1, 3))
        self._recover(picking)
        self.assertEqual(picking.backorder_rescue_state, 'recovered')
        self.assertEqual(picking.backorder_rescue_picking_count, 2)

    def test_cancelled_recovery_can_be_repeated(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        self._recover(picking).action_cancel()
        self.assertEqual(picking.backorder_rescue_state, 'pending')
        self.assertEqual(self._recover(picking).move_ids.product_uom_qty, 4)

    def test_recovery_cut_again(self):
        """What is cut in the second transfer is recovered from the second one, not from both."""
        picking = self._cut(self._transfer('receipt', [(self.desk, 10), (self.lamp, 2)]), [6, 0])
        recovery = self._cut(self._recover(picking), [3, 0])
        self.assertEqual(picking.backorder_rescue_state, 'recovered')
        self.assertEqual(recovery.backorder_rescue_state, 'pending')
        last = self._recover(recovery)
        self.assertEqual(last.move_ids.mapped('product_uom_qty'), [1, 2])

    def test_normal_backorder_of_a_recovery(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        recovery = self._recover(picking)
        self._confirmation(recovery, [3]).process()
        backorder = recovery.backorder_ids
        self.assertEqual(backorder.move_ids.product_uom_qty, 1)
        self.assertEqual(picking.backorder_rescue_state, 'recovered')
        self.assertEqual(picking.backorder_rescue_picking_count, 2)

    def test_wrong_quantities(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        for quantity in (5, -1, 0):
            with self.subTest(quantity=quantity), self.assertRaises(UserError):
                rescue = self._rescue(picking)
                rescue.line_ids.quantity = quantity
                rescue.action_recover()
        self.assertEqual(picking.backorder_rescue_state, 'pending')

    def test_repeated_line(self):
        """Two lines of the same operation cannot recover more than what is missing."""
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        rescue = self._rescue(picking)
        rescue.line_ids.copy()
        self.assertEqual(rescue.line_ids.mapped('quantity'), [4, 4])
        with self.assertRaises(UserError):
            rescue.action_recover()
        rescue.line_ids.quantity = 2
        recovery = self.env['stock.picking'].browse(rescue.action_recover()['res_id'])
        self.assertEqual(sum(recovery.move_ids.mapped('product_uom_qty')), 4)

    def test_other_unit(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 2, self.dozen)]), [0.5])
        recovery = self._recover(picking)
        self.assertEqual(recovery.move_ids.product_uom_qty, 1.5)
        self.assertEqual(recovery.move_ids.product_uom, self.dozen)
        self.assertEqual(recovery.move_ids.product_qty, 18)
        self.assertFalse(self.env['stock.picking'].search([('id', '=', picking.id), ('backorder_rescue_pending', '=', True)]))

    def test_serial_numbers(self):
        self.desk.tracking = 'serial'
        lots = self.env['stock.lot'].create([{'name': f"DESK-{number}", 'product_id': self.desk.id} for number in range(3)])
        for lot in lots:
            self._put_in_stock(self.desk, 1, lot=lot)
        picking = self._transfer('delivery', [(self.desk, 3)])
        picking.action_assign()
        picking.move_ids.move_line_ids[1:].unlink()
        picking.move_ids.picked = True
        action = picking.button_validate()
        self.env['stock.backorder.confirmation'].with_context(**action['context']).create({}).process_cancel_backorder()
        rescue = self._rescue(picking)
        self.assertTrue(rescue.has_lots)
        rescue.line_ids.quantity = 1.5
        with self.assertRaises(UserError):
            rescue.action_recover()
        recovery = self._recover(picking)
        self.assertEqual(recovery.move_ids.move_line_ids.lot_id, lots - picking.move_ids.move_line_ids.lot_id)
        self.assertEqual(recovery.state, 'assigned')

    def test_list(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        complete = self._transfer('receipt', [(self.desk, 10)])
        self._finish(complete)
        Picking = self.env['stock.picking']
        both = [('id', 'in', (picking | complete).ids)]

        def found(*domain):
            return Picking.search([*both, *domain])
        self.assertEqual(found(('backorder_rescue_cut', '=', True)), picking)
        self.assertEqual(found(('backorder_rescue_cut', '=', False)), complete)
        self.assertEqual(found(('backorder_rescue_pending', '=', True)), picking)
        recovery = self._recover(picking)
        self.assertFalse(found(('backorder_rescue_pending', '=', True)))
        self.assertEqual(found(('backorder_rescue_cut', '=', True)), picking)
        recovery.action_cancel()
        self.assertEqual(found(('backorder_rescue_pending', '=', True)), picking)
        picking.action_backorder_rescue_mark_final()
        self.assertFalse(found(('backorder_rescue_pending', '=', True)))

    def test_list_without_the_impossible(self):
        """What cannot be recovered, because of its order for instance, is not in the list of what is left."""
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        self.patch(self.env.registry['stock.move'], '_backorder_rescue_refusal', lambda move: "The order is cancelled.")
        self.assertEqual(picking.backorder_rescue_state, 'nothing')
        Picking = self.env['stock.picking']
        self.assertFalse(Picking.search([('id', '=', picking.id), ('backorder_rescue_pending', '=', True)]))
        self.assertTrue(Picking.search([('id', '=', picking.id), ('backorder_rescue_pending', '=', False)]))

    def test_empty_list_help(self):
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_backorder_rescue.stock_picking_action_backorder_rescue')
        self.assertIn("Nothing was cancelled here", action['help'])
        self.assertNotIn("Nothing was cancelled here", self.env['stock.picking'].get_empty_list_help("x"))

    def test_mark_as_final(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        self._rescue(picking).action_mark_final()
        self.assertEqual(picking.backorder_rescue_state, 'final')
        self.assertIn("final", picking.message_ids[0].body)
        self._recover(picking)
        self.assertEqual(picking.backorder_rescue_state, 'recovered')

    def test_mark_several_as_final(self):
        """Only the selected transfers that still have something to recover change."""
        recovered = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        pending = self._cut(self._transfer('receipt', [(self.lamp, 10)]), [6])
        recovery = self._recover(recovered)
        messages = recovered.message_ids
        (recovered | pending).action_backorder_rescue_mark_final()
        self.assertEqual(pending.backorder_rescue_state, 'final')
        self.assertEqual(recovered.backorder_rescue_state, 'recovered')
        self.assertEqual(recovered.message_ids, messages)
        with self.assertRaises(UserError):
            (recovered | pending).action_backorder_rescue_mark_final()
        recovery.action_cancel()
        self.assertEqual(recovered.backorder_rescue_state, 'pending')

    def test_warehouse_worker(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        recovery = self._recover(picking.with_user(self.user))
        self.assertEqual(recovery.move_ids.product_uom_qty, 4)

    def test_own_windows_only(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        rescue = self._rescue(picking)
        with self.assertRaises(AccessError):
            rescue.with_user(self.user).read(['picking_id'])
        with self.assertRaises(AccessError):
            rescue.line_ids.with_user(self.user).write({'quantity': 1})

    def test_other_company(self):
        """The window does not show data of a transfer that the user cannot open."""
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        company = self.env['res.company'].create({'name': "Another company"})
        self.user.write({'company_ids': [(6, 0, company.ids)], 'company_id': company.id})
        Rescue = self.env['myndaris.backorder.rescue'].with_user(self.user)
        with self.assertRaises(AccessError):
            Rescue.create({'picking_id': picking.id})
        rescue = self._rescue(picking)
        with self.assertRaises(AccessError):
            rescue.line_ids.with_user(self.user).create({'rescue_id': rescue.id, 'move_id': picking.move_ids.id})

    def test_without_rights(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        self.user.groups_id = self.env.ref('base.group_user')
        with self.assertRaises(AccessError):
            picking.with_user(self.user).action_backorder_rescue()

    def test_form(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        with Form(self._rescue(picking)) as form, form.line_ids.edit(0) as line:
            line.quantity = 2
        self.assertEqual(Form(picking).backorder_rescue_state, 'pending')

    def test_duplicate_is_clean(self):
        picking = self._cut(self._transfer('receipt', [(self.desk, 10)]), [6])
        picking.action_backorder_rescue_mark_final()
        self.assertFalse(picking.copy().backorder_rescue_final)
        recovery = self._recover(picking)
        self.assertFalse(recovery.copy().move_ids.backorder_rescue_origin_id)
