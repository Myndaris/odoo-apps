from odoo import fields, models


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    backorder_rescue_policy = fields.Selection(
        [
            ('allow', "Allow it"),
            ('reason', "Ask for a confirmation and a reason"),
            ('never', "Hide it, a backorder is always kept"),
        ],
        string="No Backorder Button",
        default='allow',
        required=True,
        help="What happens when somebody validates part of a transfer and wants to cancel the rest:\n"
             "* Allow it: the standard behaviour of Odoo.\n"
             "* Ask for a confirmation and a reason: the user sees what will be cancelled and writes why. "
             "The reason is kept in the transfer, which is marked as final.\n"
             "* Hide it: the remaining quantities cannot be cancelled while validating. "
             "If they will never be moved, cancel the backorder afterwards.")
