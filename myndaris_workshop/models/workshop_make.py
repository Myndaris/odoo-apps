from odoo import fields, models


class WorkshopMake(models.Model):
    _name = 'myndaris.workshop.make'
    _description = "Vehicle Make"
    _order = 'name'

    name = fields.Char(string="Make", required=True)
    active = fields.Boolean(default=True)
