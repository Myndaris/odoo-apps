from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _get_myndaris_workshop_orders(self):
        """Job orders of the invoice, to print the vehicles on it."""
        self.ensure_one()
        # sudo: the invoice prints data of the job orders whoever prints it.
        lines = self.sudo().invoice_line_ids.sale_line_ids
        return lines.order_id.myndaris_workshop_order_id
