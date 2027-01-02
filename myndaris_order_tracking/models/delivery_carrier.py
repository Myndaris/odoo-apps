from odoo import fields, models


class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'

    myndaris_tracking_pickup = fields.Boolean(
        string="Collected in the Shop",
        help="The tracking page of these orders says 'Ready to collect' instead of 'On its way'. With deliveries in one "
             "step, mark 'Ready to collect' in the order when the products are ready; with two steps (pick and ship), "
             "Odoo does it. The method 'Pick up in store' of Odoo does not need this option.")

    def _is_myndaris_tracking_pickup(self):
        """ Whether the customer comes to the shop for the products. """
        return bool(self) and (self.myndaris_tracking_pickup or self.delivery_type == 'in_store')
