from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    myndaris_workshop_order_id = fields.Many2one(
        comodel_name='myndaris.workshop.order', string="Workshop Job Order", copy=False,
        index='btree_not_null', check_company=True, ondelete='set null')
    # Art. 14.2.f of the Spanish Royal Decree 1457/1986: the expected delivery date counts from the
    # acceptance of the estimate.
    myndaris_workshop_days = fields.Integer(
        string="Working Days to Deliver", copy=False,
        help="Working days needed to have the vehicle ready after the customer accepts the "
             "estimate. The expected delivery of the job order is set when they accept it, at 18:00 "
             "of the last day.")
    myndaris_workshop_unpriced = fields.Boolean(compute='_compute_myndaris_workshop_unpriced')

    @api.depends('order_line.price_unit', 'order_line.display_type', 'myndaris_workshop_order_id')
    def _compute_myndaris_workshop_unpriced(self):
        for order in self:
            order.myndaris_workshop_unpriced = bool(order.myndaris_workshop_order_id) and any(
                not line.display_type and not line.is_downpayment and not line.price_unit
                for line in order.order_line)

    def write(self, vals):
        changed = self.filtered(
            lambda order: order.myndaris_workshop_order_id and order.state != vals['state']
        ) if 'state' in vals else self.browse()
        res = super().write(vals)
        for order in changed:
            # sudo: the customer accepts or declines the estimate from the portal.
            job = order.sudo().myndaris_workshop_order_id
            if order.state == 'sent':
                job._on_estimate_sent()
            elif order.state in ('sale', 'cancel'):
                job._on_estimate_answered(order.sudo())
        return res

    def action_view_myndaris_workshop_order(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.workshop.order',
            'view_mode': 'form',
            'res_id': self.myndaris_workshop_order_id.id,
        }

    def action_open_myndaris_estimate(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'view_mode': 'form',
            'res_id': self.id,
        }
