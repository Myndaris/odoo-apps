from odoo import fields, models


class Website(models.Model):
    _inherit = 'website'

    myndaris_poll_credit = fields.Boolean("Credit in the polls")
