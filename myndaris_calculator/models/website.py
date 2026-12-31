from odoo import fields, models


class Website(models.Model):
    _inherit = 'website'

    myndaris_calculator_retention = fields.Integer("Months to Keep the Calculator Requests", default=12)
    myndaris_calculator_credit = fields.Boolean("Show a small 'Powered by Myndaris' link in the calculators")
