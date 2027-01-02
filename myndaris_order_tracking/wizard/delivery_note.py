from odoo import fields, models


class DeliveryNoteWizard(models.TransientModel):
    _inherit = 'delivery.note.wizard'

    def _send_shipping_confirmation_email(self):
        """ The customer also sees each delivery note in the tracking page. Odoo does not keep them. """
        result = super()._send_shipping_confirmation_email()
        link = self.tracking_url
        # sudo: whoever can send the products can write that they have left.
        self.env['myndaris.tracking.shipment'].sudo().create({
            'order_id': self.so_id.id,
            'date': self.shipping_date or fields.Date.context_today(self),
            'carrier_id': self.dm_id.id,
            'parcel_number': self.tracking_ref,
            'parcel_link': link if self.so_id._is_myndaris_tracking_web_link(link) else False,
            'quantities': {
                str(line.sol_id.id): line.product_uom_qty for line in self.note_line_ids if line.product_uom_qty},
        })
        return result
