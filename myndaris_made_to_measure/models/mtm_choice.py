from odoo import fields, models


class MtmChoice(models.Model):
    _name = 'myndaris.mtm.choice'
    _description = "Made-to-Measure Choice"
    _order = 'name, id'

    name = fields.Char(
        required=True, translate=True,
        help="The question the customer answers, for example Control side or Fabric group.",
    )
