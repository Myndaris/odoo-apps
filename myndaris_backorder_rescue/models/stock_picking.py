from collections import defaultdict

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL, clean_context, float_compare, float_round
from odoo.tools.misc import formatLang


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    backorder_rescue_state = fields.Selection(
        [
            ('pending', "To Recover"),
            ('recovered', "Recovered"),
            ('nothing', "Nothing to Recover"),
            ('final', "Marked as Final"),
        ],
        string="Cancelled Quantities", compute='_compute_backorder_rescue', compute_sudo=True,
        help="* To Recover: part of the transfer was cancelled when it was validated.\n"
             "* Recovered: the cancelled quantities are in another transfer.\n"
             "* Nothing to Recover: the order is cancelled, needs less now or has the rest in another transfer.\n"
             "* Marked as Final: somebody confirmed that the rest will never be moved, or gave a reason to cancel it.")
    backorder_rescue_summary = fields.Char("What Was Cancelled", compute='_compute_backorder_rescue', compute_sudo=True)
    backorder_rescue_picking_count = fields.Integer(
        "Recovery Transfers", compute='_compute_backorder_rescue', compute_sudo=True)
    backorder_rescue_cut = fields.Boolean(
        "Has Cancelled Quantities", compute='_compute_backorder_rescue', compute_sudo=True,
        search='_search_backorder_rescue_cut')
    backorder_rescue_pending = fields.Boolean(
        "Not Recovered Yet", compute='_compute_backorder_rescue', compute_sudo=True,
        search='_search_backorder_rescue_pending')
    backorder_rescue_final = fields.Boolean("Cancelled for Good", copy=False, readonly=True)
    backorder_rescue_date = fields.Datetime("Last Recovery", copy=False, readonly=True)
    backorder_rescue_reason = fields.Char("No Backorder Reason", copy=False, readonly=True)

    @api.depends(
        'state', 'backorder_rescue_final', 'move_ids.state', 'move_ids.product_uom_qty', 'move_ids.quantity',
        'move_ids.backorder_rescue_move_ids.state', 'move_ids.backorder_rescue_move_ids.product_uom_qty')
    def _compute_backorder_rescue(self):
        for picking in self:
            lines = picking._backorder_rescue_lines()
            picking.backorder_rescue_cut = bool(lines)
            picking.backorder_rescue_summary = picking._backorder_rescue_get_summary(lines)
            picking.backorder_rescue_picking_count = len(picking.move_ids.backorder_rescue_move_ids.picking_id)
            if not lines:
                picking.backorder_rescue_state = False
            elif picking.backorder_rescue_final:
                picking.backorder_rescue_state = 'final'
            elif any(line['missing'] for line in lines):
                picking.backorder_rescue_state = 'pending'
            elif any(line['recovered'] for line in lines):
                picking.backorder_rescue_state = 'recovered'
            else:
                picking.backorder_rescue_state = 'nothing'
            picking.backorder_rescue_pending = picking.backorder_rescue_state == 'pending'

    def _search_backorder_rescue_cut(self, operator, value):
        return [('id', 'in' if (operator == '=') == bool(value) else 'not in', self._backorder_rescue_query(SQL("0")))]

    def _search_backorder_rescue_pending(self, operator, value):
        recovered = SQL("""
            COALESCE((
                SELECT SUM(rm.product_qty)
                  FROM stock_move rm
             LEFT JOIN stock_picking rp ON rp.id = rm.picking_id
                 WHERE rm.backorder_rescue_origin_id = sm.id
                   AND (rm.state != 'cancel' OR rp.state = 'done')
            ), 0) * sm.product_uom_qty / NULLIF(sm.product_qty, 0)""")
        domain = [
            '&',
            ('id', 'in', self._backorder_rescue_query(recovered)),
            ('backorder_rescue_final', '=', False),
        ]
        # The order may need less now. Only the latest transfers are checked one by one, so that the list stays fast
        latest = self.search(domain, order='date_done desc, id desc', limit=1000)
        not_needed = latest.filtered(lambda picking: not picking.backorder_rescue_pending)
        domain = ['&', *domain, ('id', 'not in', not_needed.ids)]
        return domain if (operator == '=') == bool(value) else ['!', *domain]

    def _backorder_rescue_query(self, recovered):
        """Validated transfers with a demand higher than what was done plus what was recovered."""
        self.env['stock.move'].flush_model([
            'picking_id', 'state', 'product_qty', 'product_uom_qty', 'quantity', 'backorder_rescue_origin_id'])
        self.env['stock.picking'].flush_model(['state'])
        return SQL(
            """(
                SELECT sm.picking_id
                  FROM stock_move sm
                  JOIN stock_picking sp ON sp.id = sm.picking_id
                 WHERE sp.state = 'done'
                   AND sm.state IN ('done', 'cancel')
                   AND ROUND((
                           sm.product_uom_qty
                           - CASE WHEN sm.state = 'done' THEN COALESCE(sm.quantity, 0) ELSE 0 END
                           - %s
                       )::numeric, %s) > 0
            )""",
            recovered, self.env['decimal.precision'].precision_get('Product Unit of Measure'))

    def _backorder_rescue_lines(self):
        """What was cancelled in each operation of the transfer and how much of it can be recovered.

        * cancelled: demand that was not done.
        * recovered: part of it that is already in other transfers created by this module.
        * missing: the part of the rest that can be recovered now, never more than what the sales or purchase order still needs.
        """
        self.ensure_one()
        lines = []
        taken = defaultdict(float)
        for move in self.sudo().move_ids:  # the orders may be out of reach for the warehouse
            cancelled = move._backorder_rescue_cancelled_qty()
            if not cancelled:
                continue
            unit, product_unit = move.product_uom, move.product_id.uom_id
            recovered = move._backorder_rescue_recovered_qty()
            missing = max(float_round(cancelled - recovered, precision_rounding=unit.rounding), 0.0)
            note = move._backorder_rescue_refusal()
            if note:
                missing = 0.0
            rooms = move._backorder_rescue_order_rooms() if missing else []
            for order_line, room in rooms:
                room = product_unit._compute_quantity(
                    max(room - taken[order_line], 0.0), unit, rounding_method='HALF-UP')
                if float_compare(room, missing, precision_rounding=unit.rounding) < 0:
                    missing = room
                    note = self.env._("The order needs less now or has the rest in another transfer.")
            for order_line in {order_line for order_line, _room in rooms}:
                taken[order_line] += unit._compute_quantity(missing, product_unit, round=False)
            lines.append({
                'move': move,
                'cancelled': cancelled,
                'recovered': recovered,
                'missing': missing,
                'note': note or False,
            })
        return lines

    def _backorder_rescue_format_qty(self, quantity):
        digits = 0 if float(quantity).is_integer() else self.env['decimal.precision'].precision_get('Product Unit of Measure')
        return formatLang(self.env, quantity, digits=digits)

    def _backorder_rescue_get_summary(self, lines):
        names = [
            self.env._(
                "%(product)s (%(quantity)s %(unit)s)",
                product=line['move'].product_id.display_name,
                quantity=self._backorder_rescue_format_qty(line['cancelled']),
                unit=line['move'].product_uom.name)
            for line in lines
        ]
        if len(names) > 3:
            return self.env._("%(products)s and %(number)s more", products=", ".join(names[:3]), number=len(names) - 3)
        return ", ".join(names)

    def _backorder_rescue_note(self, text, quantities):
        """Body of a message: a sentence and a list of products.

        :param quantities: list of (move, quantity)
        """
        items = Markup().join(
            Markup("<li>%s</li>") % self.env._(
                "%(product)s: %(quantity)s %(unit)s",
                product=move.product_id.display_name,
                quantity=self._backorder_rescue_format_qty(quantity),
                unit=move.product_uom.name)
            for move, quantity in quantities)
        return Markup("<div>%s</div><ul>%s</ul>") % (text, items)

    @api.model
    def get_empty_list_help(self, help_message):
        if self.env.context.get('backorder_rescue_list'):
            return help_message
        return super().get_empty_list_help(help_message)

    def action_backorder_rescue(self):
        self.ensure_one()
        self.check_access('write')
        lines = self._backorder_rescue_lines()
        if not any(line['missing'] for line in lines):
            notes = {line['note'] for line in lines if line['note']}
            raise UserError("\n".join([self.env._("There is nothing left to recover in %s.", self.name), *sorted(notes)]))
        wizard = self.env['myndaris.backorder.rescue'].create({
            'picking_id': self.id,
            'line_ids': [
                (0, 0, {
                    'move_id': line['move'].id,
                    'done_qty': line['move'].product_uom_qty - line['cancelled'],
                    'recovered_qty': line['recovered'],
                    'missing_qty': line['missing'],
                    'quantity': line['missing'],
                    'note': line['note'],
                })
                for line in lines
            ],
        })
        return {
            'name': self.env._("Recover What Is Missing"),
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.backorder.rescue',
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    def action_backorder_rescue_mark_final(self):
        pickings = self.filtered('backorder_rescue_pending')
        if not pickings:
            raise UserError(self.env._("There is nothing to mark as final: these transfers have nothing left to recover."))
        pickings.backorder_rescue_final = True
        body = self.env._("The cancelled quantities were marked as final: they will not be recovered.")
        pickings._message_log_batch(bodies={picking.id: body for picking in pickings})

    def action_backorder_rescue_open(self):
        """Transfers created to recover what was cancelled in this one."""
        self.ensure_one()
        pickings = self.move_ids.backorder_rescue_move_ids.picking_id
        action = {
            'name': self.env._("Recovery Transfers"),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'context': {'create': False},
        }
        if len(pickings) == 1:
            return {**action, 'res_id': pickings.id, 'view_mode': 'form', 'views': [(False, 'form')]}
        return {**action, 'domain': [('id', 'in', pickings.ids)], 'view_mode': 'list,form'}

    def _backorder_rescue_create(self, quantities, scheduled_date):
        """Create the transfer with the recovered quantities, as Odoo would have done with "Create Backorder".

        :param quantities: list of (move, quantity in the unit of the move)
        """
        self.ensure_one()
        picking = self.with_company(self.company_id).with_context(clean_context(self.env.context))
        recovery = picking._create_backorder_picking()
        recovery.user_id = False
        vals_list = []
        for move, quantity in quantities:
            move = move.with_env(picking.env)
            vals_list += move.copy_data({
                **move._prepare_move_split_vals(quantity),
                **move._backorder_rescue_chain_vals(quantity),
                'picking_id': recovery.id,
                'date': scheduled_date,
                'backorder_rescue_origin_id': move.id,
            })
        moves = picking.env['stock.move'].create(vals_list)
        moves.with_context(bypass_procurement_creation=True)._action_confirm(merge=False)
        moves._recompute_state()
        if recovery.picking_type_id.reservation_method == 'at_confirm':
            recovery.action_assign()

        text = self.env._("The cancelled quantities were recovered in %s:", recovery._get_html_link())
        picking.message_post(body=self._backorder_rescue_note(text, quantities))
        text = self.env._("Created to recover the quantities cancelled in %s:", picking._get_html_link())
        recovery.message_post(body=self._backorder_rescue_note(text, quantities))
        for order in self.move_ids.browse([move.id for move, _quantity in quantities]).sudo()._backorder_rescue_orders():
            text = self.env._(
                "The quantities cancelled in %(original)s were recovered in %(recovery)s:",
                original=picking._get_html_link(), recovery=recovery._get_html_link())
            order_quantities = [
                (move, quantity) for move, quantity in quantities if order in move.sudo()._backorder_rescue_orders()]
            order.message_post(body=self._backorder_rescue_note(text, order_quantities))
        return recovery

    def _action_done(self):
        res = super()._action_done()
        reason = self.env.context.get('backorder_rescue_reason')
        if reason and self.env.context.get('cancel_backorder'):
            asked_ids = self.env.context.get('picking_ids_not_to_backorder') or []
            for picking in self.filtered(lambda p: p.id in asked_ids and p.state == 'done'):
                cut = [(line['move'], line['cancelled']) for line in picking._backorder_rescue_lines()]
                if cut:
                    # Whoever gives a reason knows what is being cancelled. It can still be recovered
                    picking.write({'backorder_rescue_reason': reason, 'backorder_rescue_final': True})
                    text = self.env._("No backorder. Reason: %s", reason)
                    picking.message_post(body=picking._backorder_rescue_note(text, cut))
        return res
