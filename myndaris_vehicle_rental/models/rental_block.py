from odoo import api, fields, models
from odoo.exceptions import ValidationError


class RentalBlock(models.Model):
    _name = 'myndaris.rental.block'
    _description = "Vehicle out of Service"
    _order = 'date_start desc, id desc'
    _rec_name = 'reason'

    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle', string="Vehicle", required=True, index=True, ondelete='cascade',
        domain=[('myndaris_rental_ok', '=', True)])
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    reason = fields.Char(string="Reason", required=True, help="For example: workshop, inspection, sold.")
    date_start = fields.Datetime(string="From", required=True, default=fields.Datetime.now)
    date_end = fields.Datetime(string="To", required=True)

    @api.constrains('vehicle_id', 'date_start', 'date_end')
    def _check_dates(self):
        self.vehicle_id._lock_myndaris_rental()
        for block in self:
            if block.date_end <= block.date_start:
                raise ValidationError(self.env._("The end must be later than the start."))
            busy = self.env['myndaris.rental.booking']._get_overlapping(
                block.vehicle_id, block.date_start, block.date_end, margin=0)
            if busy:
                raise ValidationError(self.env._(
                    "The vehicle is already booked on those dates (%s). Move that rental to another "
                    "vehicle first.", ", ".join(busy.mapped('name'))))
