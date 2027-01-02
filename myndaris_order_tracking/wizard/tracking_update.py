from odoo import api, fields, models
from odoo.exceptions import UserError


class MyndarisTrackingUpdate(models.TransientModel):
    _name = 'myndaris.tracking.update'
    _description = "Update the Tracking of Several Orders"

    order_ids = fields.Many2many('sale.order', string="Orders", required=True)
    step_id = fields.Many2one(
        'myndaris.tracking.step', string="Step Reached",
        help="Empty: the orders stay in their current step. 'Delivered' also marks 'Collected' or 'Completed' in the "
             "orders that have that step instead.")
    date = fields.Datetime(string="Date", required=True, default=fields.Datetime.now)
    expected_date = fields.Date(
        string="New Expected Date", help="Empty: the expected date of each order does not change.")
    note = fields.Text(string="New Public Note", help="Empty: the note of each order does not change.")
    send_mail = fields.Boolean(string="Email the Customers")

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if 'order_ids' in fields_list and self.env.context.get('active_model') == 'sale.order':
            orders = self.env['sale.order'].browse(self.env.context.get('active_ids', []))
            values['order_ids'] = [fields.Command.set(orders.filtered(lambda order: order.state in ('sent', 'sale')).ids)]
        return values

    def action_apply(self):
        self.ensure_one()
        if not self.order_ids:
            raise UserError(self.env._("Choose at least one order that is not a draft or cancelled."))
        note = (self.note or '').strip()
        if not (self.step_id or self.expected_date or note or self.send_mail):
            raise UserError(self.env._("Choose a step, a date or a note."))
        # One single email at the end, with everything.
        orders = self.order_ids.with_context(myndaris_tracking_no_mail=True)
        values = {}
        if note:
            values['myndaris_tracking_note'] = note
        if self.expected_date:
            values['myndaris_tracking_date'] = self.expected_date
        if values:
            orders.write(values)
        # Each order has its own steps: the one chosen can have another name in some orders, or not exist.
        skipped = orders.browse()
        if self.step_id:
            for order in orders:
                step = order._get_myndaris_tracking_own_step(self.step_id)
                if step:
                    order._mark_myndaris_tracking_step(step, self.date)
                else:
                    skipped += order
        updated = orders if values else orders - skipped
        mailed = orders.browse()
        if self.send_mail:
            mailed = updated._send_myndaris_tracking_news()
        elif note:
            mailed = updated._filter_myndaris_tracking_note_mail()._send_myndaris_tracking_news()
        messages = [self.env._("Orders updated: %s.", len(updated))]
        if mailed:
            messages.append(self.env._("Emails: %s.", len(mailed)))
        if skipped:
            messages.append(self.env._("Orders left in their step, because they do not have the one chosen: %s.", len(skipped)))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'warning' if skipped else 'success',
                'message': ' '.join(messages),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
