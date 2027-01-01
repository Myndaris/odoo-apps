from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    myndaris_rental_booking_id = fields.Many2one(
        comodel_name='myndaris.rental.booking', string="Vehicle Rental", index='btree_not_null',
        readonly=True, copy=False, ondelete='set null')

    def _is_active_myndaris_rental_invoice(self):
        """Whether there is an invoice and it has not been cancelled or fully credited."""
        return bool(self) and self.state != 'cancel' and self.payment_state != 'reversed'

    def action_view_myndaris_rental(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.rental.booking',
            'view_mode': 'form',
            'res_id': self.myndaris_rental_booking_id.id,
        }
