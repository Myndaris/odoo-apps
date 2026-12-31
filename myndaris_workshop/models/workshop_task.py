from odoo import api, fields, models
from odoo.exceptions import ValidationError


class WorkshopTask(models.Model):
    _name = 'myndaris.workshop.task'
    _description = "Workshop Task"
    _order = 'order_id desc, sequence, id'
    _check_company_auto = True

    order_id = fields.Many2one(
        comodel_name='myndaris.workshop.order', string="Job Order", required=True, index=True,
        ondelete='cascade', check_company=True)
    company_id = fields.Many2one(related='order_id.company_id', store=True, index=True)
    vehicle_id = fields.Many2one(related='order_id.vehicle_id', store=True)
    order_state = fields.Selection(related='order_id.state', store=True, string="Job Order Status")
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Task", required=True)
    mechanic_id = fields.Many2one(
        comodel_name='myndaris.workshop.mechanic', string="Mechanic", index='btree_not_null',
        compute='_compute_mechanic_id', store=True, readonly=False, check_company=True,
        ondelete='restrict')
    planned_hours = fields.Float(string="Planned Hours")
    spent_hours = fields.Float(string="Hours Spent")
    started_at = fields.Datetime(string="Started at", readonly=True, copy=False)
    done = fields.Boolean(string="Done", copy=False)
    sale_line_id = fields.Many2one(
        comodel_name='sale.order.line', string="Estimate Line", index='btree_not_null',
        ondelete='set null', copy=False, readonly=True)

    @api.depends('order_id.mechanic_id')
    def _compute_mechanic_id(self):
        for task in self:
            task.mechanic_id = task.mechanic_id or task.order_id.mechanic_id

    @api.constrains('planned_hours', 'spent_hours')
    def _check_hours(self):
        if any(task.planned_hours < 0 or task.spent_hours < 0 for task in self):
            raise ValidationError(self.env._("The hours cannot be negative."))

    def write(self, vals):
        if vals.get('done'):
            self.action_stop()
        return super().write(vals)

    def action_start(self):
        self.filtered(lambda task: not task.started_at).write(
            {'started_at': fields.Datetime.now(), 'done': False})

    def action_stop(self):
        now = fields.Datetime.now()
        for task in self.filtered('started_at'):
            task.write({
                'spent_hours': task.spent_hours + (now - task.started_at).total_seconds() / 3600,
                'started_at': False,
            })
