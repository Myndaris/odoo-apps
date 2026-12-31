from odoo import fields, models


class WorkshopMechanic(models.Model):
    _name = 'myndaris.workshop.mechanic'
    _description = "Workshop Mechanic"
    _order = 'sequence, name'
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    user_id = fields.Many2one(
        comodel_name='res.users',
        string="Odoo User",
        domain=[('share', '=', False)],
        ondelete='set null',
        help="Optional. The mechanics do not need an Odoo user to appear in the job orders.",
    )
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", default=lambda self: self.env.company)
