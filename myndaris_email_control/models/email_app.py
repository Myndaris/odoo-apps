from odoo import fields, models


class MyndarisEmailApp(models.Model):
    _name = 'myndaris.email.app'
    _description = "App that Sends Automatic Emails"
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=500)
