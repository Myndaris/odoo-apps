import io
from datetime import datetime, timedelta

from PIL import Image

from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user
from odoo.tools import BinaryBytes

START = datetime(2030, 3, 4, 9, 0)


def make_image():
    stream = io.BytesIO()
    Image.new('RGB', (64, 48), '#1A5FB4').save(stream, 'PNG')
    return stream.getvalue()


def binary_value(content):
    """Value to write in a binary field."""
    return BinaryBytes(content)


class RentalMixin:
    """Company in Spain with two vehicles and one rate, without depending on the sample data."""

    @classmethod
    def _prepare_rental(cls):
        cls.env.user.tz = 'UTC'
        cls.company = cls.env.company
        cls.company.sudo().write({
            'myndaris_rental_turnaround': 60,
            'myndaris_rental_grace': 59,
            'myndaris_rental_spain': True,
            'myndaris_rental_retention_years': 3,
            'myndaris_rental_warning_hours': 6,
        })
        cls.env['myndaris.rental.season'].search([]).active = False
        cls.rate = cls.env['myndaris.rental.rate'].create({
            'name': "Test Rate", 'price_day': 50, 'price_week': 300, 'km_day': 200, 'price_km': 0.2,
            'price_fuel': 12, 'price_late_hour': 10, 'deposit': 300, 'min_age': 21,
            'min_licence_years': 2,
        })
        cls.extra = cls.env['myndaris.rental.extra'].create({
            'name': "Test Seat", 'price': 5, 'charge_by': 'day', 'max_days': 10})
        cls.location = cls.env['myndaris.rental.location'].create({
            'name': "Test Office", 'city': "Valencia"})
        brand = cls.env['fleet.vehicle.model.brand'].create({'name': "Norden"})
        cls.model = cls.env['fleet.vehicle.model'].create({'name': "Ibex", 'brand_id': brand.id})
        cls.vehicle, cls.other_vehicle = cls.env['fleet.vehicle'].create([{
            'model_id': cls.model.id, 'license_plate': plate, 'myndaris_rental_ok': True,
            'myndaris_rental_rate_id': cls.rate.id, 'company_id': cls.company.id,
        } for plate in ("TEST 001", "TEST 002")])
        cls.partner = cls.env['res.partner'].create({
            'name': "Rosa Prats Vidal", 'email': 'rosa@example.com', 'phone': "+34 600 000 000",
            'street': "Main Street 1", 'city': "Valencia"})

    @classmethod
    def _create_booking(cls, start=START, days=3, **values):
        return cls.env['myndaris.rental.booking'].create({
            'partner_id': cls.partner.id,
            'vehicle_id': cls.vehicle.id,
            'date_start': start,
            'date_end': start + timedelta(days=days),
            'pickup_location_id': cls.location.id,
            'return_location_id': cls.location.id,
            **values,
        })

    @classmethod
    def _add_driver(cls, booking, **values):
        return cls.env['myndaris.rental.person'].create({
            'booking_id': booking.id, 'first_name': "Rosa", 'surname1': "Prats", 'surname2': "Vidal",
            'sex': 'female', 'birth_date': '1990-05-02', 'nationality_id': cls.env.ref('base.es').id,
            'document_type': 'dni', 'document_number': "12345678-z", 'street': "Main Street 1",
            'city': "Valencia", 'country_id': cls.env.ref('base.es').id, 'mobile': "+34 600 000 000",
            'licence_number': "12345678Z", 'licence_class': "B", 'licence_date': '2010-01-01',
            'licence_expiry': '2035-01-01', 'licence_support': "AB123", **values,
        })

    @classmethod
    def _hand_over(cls, booking, odometer=10000, fuel='8'):
        if booking.state == 'draft':
            booking.action_book()
        booking.action_check_out()
        booking.write({
            'date_out': booking.date_start, 'odometer_out': odometer, 'fuel_out': fuel})
        booking.action_confirm_check_out()

    @classmethod
    def _bring_back(cls, booking, odometer=10100, fuel='8', date=None):
        booking.action_check_in()
        booking.write({
            'date_in': date or booking.date_end, 'odometer_in': odometer, 'fuel_in': fuel})
        booking.action_confirm_check_in()


class RentalCommon(RentalMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._prepare_rental()
        company = {'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)]}
        cls.desk_user = new_test_user(
            cls.env, login='rental_desk', groups='myndaris_vehicle_rental.group_user', **company)
        cls.identity_user = new_test_user(
            cls.env, login='rental_identity', groups='myndaris_vehicle_rental.group_identity', **company)
