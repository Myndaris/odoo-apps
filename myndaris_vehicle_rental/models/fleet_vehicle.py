from datetime import datetime, time, timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL


class FleetVehicle(models.Model):
    _inherit = 'fleet.vehicle'

    myndaris_rental_ok = fields.Boolean(
        string="For Rent", help="Show this vehicle in the planning and in the rentals.")
    myndaris_rental_rate_id = fields.Many2one(
        comodel_name='myndaris.rental.rate', string="Rental Rate", index='btree_not_null',
        ondelete='restrict')
    myndaris_rental_type = fields.Selection(
        selection=[
            ('car', "Car"),
            ('van', "Van"),
            ('truck', "Truck"),
            ('motorbike', "Motorbike"),
            ('motorhome', "Motorhome"),
            ('other', "Other"),
        ],
        string="Rental Type", default='car')
    myndaris_rental_gps = fields.Char(
        string="GPS Device", help="Number of the locator of the vehicle, if it has one.")
    myndaris_rental_damage_ids = fields.One2many(
        comodel_name='myndaris.rental.damage', inverse_name='vehicle_id', string="Damages")
    myndaris_rental_count = fields.Integer(
        string="Number of Rentals", compute='_compute_myndaris_rental_count')
    myndaris_rental_damage_count = fields.Integer(
        string="Open Damages", compute='_compute_myndaris_rental_count')
    myndaris_rental_status = fields.Selection(
        selection=[
            ('free', "Free"),
            ('booked', "Booked today"),
            ('out', "On rent"),
            ('late', "Late"),
            ('blocked', "Out of service"),
        ],
        string="Rental Status", compute='_compute_myndaris_rental_status')

    def _compute_myndaris_rental_count(self):
        rentals = dict(self.env['myndaris.rental.booking']._read_group(
            [('vehicle_id', 'in', self.ids), ('state', 'in', ('booked', 'out', 'returned'))],
            ['vehicle_id'], ['__count']))
        damages = dict(self.env['myndaris.rental.damage']._read_group(
            [('vehicle_id', 'in', self.ids), ('repaired', '=', False)],
            ['vehicle_id'], ['__count']))
        for vehicle in self:
            vehicle.myndaris_rental_count = rentals.get(vehicle, 0)
            vehicle.myndaris_rental_damage_count = damages.get(vehicle, 0)

    def _compute_myndaris_rental_status(self):
        now = fields.Datetime.now()
        Booking = self.env['myndaris.rental.booking']
        tomorrow = Booking._to_utc(
            datetime.combine(Booking._to_local(now).date() + timedelta(days=1), time()))
        # sudo: a vehicle shared between companies can be on rent in another one.
        rentals = Booking.sudo().search([
            ('vehicle_id', 'in', self.ids),
            '|', ('state', '=', 'out'),
            '&', '&', ('state', '=', 'booked'), ('date_start', '<', tomorrow), ('date_end', '>', now),
        ])
        blocked = self.env['myndaris.rental.block'].sudo().search([
            ('vehicle_id', 'in', self.ids), ('date_start', '<=', now), ('date_end', '>', now),
        ]).vehicle_id
        for vehicle in self:
            own = rentals.filtered(lambda rental: rental.vehicle_id.id == vehicle.id)
            out = own.filtered(lambda rental: rental.state == 'out')
            if out:
                vehicle.myndaris_rental_status = 'late' if any(out.mapped('is_late')) else 'out'
            elif vehicle.id in blocked.ids:
                vehicle.myndaris_rental_status = 'blocked'
            else:
                vehicle.myndaris_rental_status = 'booked' if own else 'free'

    @api.constrains('myndaris_rental_ok', 'myndaris_rental_rate_id')
    def _check_myndaris_rental_rate(self):
        missing = self.filtered(
            lambda vehicle: vehicle.myndaris_rental_ok and not vehicle.myndaris_rental_rate_id)
        if missing:
            raise ValidationError(self.env._(
                "The vehicles for rent need a rate, or they would be rented for free. Choose the rental "
                "rate first and then mark \"For Rent\": %s", ", ".join(missing.mapped('display_name'))))

    def _lock_myndaris_rental(self):
        """Make the people who book the same vehicle at the same time wait for each other.

        Nobody can see a rental that another person is still saving. As both write this row, the second
        one gets a serialization error and Odoo repeats the request, which then finds the first rental.
        """
        if self.ids:
            self.env.cr.execute(SQL(
                "UPDATE fleet_vehicle SET myndaris_rental_ok = myndaris_rental_ok WHERE id = ANY(%s)",
                self.ids))

    def action_view_myndaris_rentals(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_vehicle_rental.rental_booking_action')
        action.update({
            'domain': [('vehicle_id', '=', self.id)],
            'context': {'default_vehicle_id': self.id},
        })
        return action

    def action_view_myndaris_damages(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_vehicle_rental.rental_damage_action')
        action.update({
            'domain': [('vehicle_id', '=', self.id)],
            'context': {'default_vehicle_id': self.id, 'search_default_open': 1},
        })
        return action

    def action_create_myndaris_rental(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.rental.booking',
            'view_mode': 'form',
            'context': {'default_vehicle_id': self.id},
        }
