from odoo import fields, models


class MyndarisTrackingEvent(models.Model):
    _name = 'myndaris.tracking.event'
    _description = "Order Tracking Step Marked by Hand"
    _order = 'date, id'
    _rec_name = 'step_id'

    order_id = fields.Many2one('sale.order', string="Order", required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='order_id.company_id', store=True, index=True)
    step_id = fields.Many2one('myndaris.tracking.step', string="Step", required=True, ondelete='cascade', index=True)
    date = fields.Datetime(string="Date", required=True, default=fields.Datetime.now)

    _sql_constraints = [
        ('order_step_unique', 'UNIQUE(order_id, step_id)', "This step is already marked in the order."),
    ]
