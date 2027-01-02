from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class StockBackorderConfirmation(models.TransientModel):
    _inherit = 'stock.backorder.confirmation'

    backorder_rescue_hide = fields.Boolean(compute='_compute_backorder_rescue_hide')
    backorder_rescue_cut = fields.Html("What Will Be Cancelled", compute='_compute_backorder_rescue_cut')
    backorder_rescue_reason = fields.Char("Reason")

    @api.depends('pick_ids')
    def _compute_backorder_rescue_hide(self):
        for wizard in self:
            wizard.backorder_rescue_hide = 'never' in wizard.pick_ids.picking_type_id.mapped('backorder_rescue_policy')

    @api.depends('pick_ids', 'backorder_confirmation_line_ids.to_backorder')
    def _compute_backorder_rescue_cut(self):
        for wizard in self:
            body = Markup()
            pickings = wizard._backorder_rescue_pickings()
            for picking in pickings:
                cut = [
                    (move, move.product_uom_qty - move._get_picked_quantity())
                    for move in picking.move_ids
                    if move.state not in ('done', 'cancel')
                    and float_compare(
                        move.product_uom_qty, move._get_picked_quantity(), precision_rounding=move.product_uom.rounding) > 0
                ]
                body += picking._backorder_rescue_note(picking.name if len(pickings) > 1 else "", cut)
            wizard.backorder_rescue_cut = body

    def _backorder_rescue_pickings(self):
        """Transfers that lose their remaining quantities: all, or the ones not ticked when there is a list."""
        self.ensure_one()
        if self.show_transfers:
            return self.backorder_confirmation_line_ids.filtered(lambda line: not line.to_backorder).picking_id
        return self.pick_ids

    def _backorder_rescue_check(self):
        """Apply the policy of the operation types. Returns the window that asks for the reason, if it is needed."""
        pickings = self._backorder_rescue_pickings()
        blocked = pickings.filtered(lambda picking: picking.picking_type_id.backorder_rescue_policy == 'never')
        if blocked:
            raise UserError(self.env._(
                "The remaining quantities of %(transfers)s cannot be cancelled here: the operation type %(types)s always "
                "keeps a backorder. Create it and, if the rest will never be moved, cancel it afterwards.",
                transfers=", ".join(blocked.mapped('name')),
                types=", ".join(blocked.picking_type_id.mapped('name'))))
        if (self.backorder_rescue_reason or '').strip():
            return False
        if 'reason' not in pickings.picking_type_id.mapped('backorder_rescue_policy'):
            return False
        return {
            'name': self.env._("Cancel the Remaining Quantities?"),
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('myndaris_backorder_rescue.stock_backorder_confirmation_view_form_reason').id, 'form')],
            'target': 'new',
            'context': self.env.context,
        }

    def _backorder_rescue_with_reason(self):
        return self.with_context(backorder_rescue_reason=(self.backorder_rescue_reason or '').strip())

    def process(self):
        if self.show_transfers and self._backorder_rescue_pickings():
            action = self._backorder_rescue_check()
            if action:
                return action
            self = self._backorder_rescue_with_reason()
        return super().process()

    def process_cancel_backorder(self):
        action = self._backorder_rescue_check()
        if action:
            return action
        self = self._backorder_rescue_with_reason()
        return super().process_cancel_backorder()

    def action_backorder_rescue_confirm(self):
        """Button of the window that asks for the reason."""
        self.ensure_one()
        if not (self.backorder_rescue_reason or '').strip():
            raise UserError(self.env._("Write the reason why the remaining quantities are cancelled."))
        return self.process() if self.show_transfers else self.process_cancel_backorder()
