from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero, float_round


class BackorderRescue(models.TransientModel):
    _name = 'myndaris.backorder.rescue'
    _description = "Recover Cancelled Quantities"

    picking_id = fields.Many2one('stock.picking', "Transfer", required=True, readonly=True, ondelete='cascade')
    partner_id = fields.Many2one(related='picking_id.partner_id')
    origin = fields.Char(related='picking_id.origin')
    reason = fields.Char(related='picking_id.backorder_rescue_reason')
    scheduled_date = fields.Datetime(
        "Scheduled Date", required=True, default=fields.Datetime.now,
        help="When you expect to receive or deliver the missing quantities.")
    line_ids = fields.One2many('myndaris.backorder.rescue.line', 'rescue_id', "Missing Products")
    has_lots = fields.Boolean(compute='_compute_hints')
    has_notes = fields.Boolean(compute='_compute_hints')

    @api.depends('line_ids.product_id', 'line_ids.note')
    def _compute_hints(self):
        for rescue in self:
            rescue.has_lots = any(product.tracking in ('lot', 'serial') for product in rescue.line_ids.product_id)
            rescue.has_notes = any(rescue.line_ids.mapped('note'))

    @api.constrains('picking_id')
    def _check_picking_access(self):
        # The window shows data of the transfer, so it is only for those who can open it
        self.picking_id.sudo(False).check_access('read')

    def action_recover(self):
        self.ensure_one()
        picking = self.picking_id
        picking.check_access('write')
        # Writing first makes a second user who recovers the same transfer at the same time wait and start again
        picking.write({'backorder_rescue_date': fields.Datetime.now(), 'backorder_rescue_final': False})
        picking.flush_recordset()
        missing = {line['move']: line['missing'] for line in picking._backorder_rescue_lines()}
        quantities = []
        for line in self.line_ids:
            move, unit = line.move_id, line.move_id.product_uom
            if float_is_zero(line.quantity, precision_rounding=unit.rounding):
                continue
            if line.quantity < 0:
                raise UserError(self.env._("The quantity of %s cannot be negative.", move.product_id.display_name))
            available = missing.get(move, 0.0)
            missing[move] = available - line.quantity
            if float_compare(line.quantity, available, precision_rounding=unit.rounding) > 0:
                raise UserError(self.env._(
                    "%(product)s: you can recover up to %(quantity)s %(unit)s. Change the quantity, or close this "
                    "window and open it again if somebody has just recovered it.",
                    product=move.product_id.display_name,
                    quantity=picking._backorder_rescue_format_qty(available),
                    unit=unit.name))
            product_quantity = unit._compute_quantity(line.quantity, move.product_id.uom_id, rounding_method='HALF-UP')
            if move.product_id.tracking == 'serial' and not product_quantity.is_integer():
                raise UserError(self.env._(
                    "%s has serial numbers: write a whole number of units.", move.product_id.display_name))
            quantities.append((move, float_round(line.quantity, precision_rounding=unit.rounding)))
        if not quantities:
            raise UserError(self.env._("Write the quantity to recover in at least one line."))
        recovery = picking._backorder_rescue_create(quantities, self.scheduled_date)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'res_id': recovery.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    def action_mark_final(self):
        self.ensure_one()
        self.picking_id.action_backorder_rescue_mark_final()
        return {'type': 'ir.actions.act_window_close'}


class BackorderRescueLine(models.TransientModel):
    _name = 'myndaris.backorder.rescue.line'
    _description = "Line of Recover Cancelled Quantities"

    rescue_id = fields.Many2one('myndaris.backorder.rescue', required=True, ondelete='cascade')
    move_id = fields.Many2one('stock.move', required=True, readonly=True, ondelete='cascade')
    product_id = fields.Many2one(related='move_id.product_id')
    product_uom_id = fields.Many2one(related='move_id.product_uom', string="Unit")
    demand_qty = fields.Float(related='move_id.product_uom_qty', string="Planned")
    done_qty = fields.Float("Done", digits='Product Unit of Measure', readonly=True)
    recovered_qty = fields.Float("Already Recovered", digits='Product Unit of Measure', readonly=True)
    missing_qty = fields.Float("Missing", digits='Product Unit of Measure', readonly=True)
    quantity = fields.Float("To Recover", digits='Product Unit of Measure')
    note = fields.Char(readonly=True)

    @api.constrains('move_id')
    def _check_move_access(self):
        self.move_id.sudo(False).check_access('read')
