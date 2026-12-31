from odoo import fields, models


class StoreService(models.Model):
    _name = 'myndaris.store.service'
    _description = "Store Service"
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    store_ids = fields.Many2many('myndaris.store', string="Stores")
