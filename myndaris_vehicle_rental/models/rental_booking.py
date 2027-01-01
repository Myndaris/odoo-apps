import logging
import math
import re
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from stdnum import iban, luhn

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import BinaryBytes, format_date, format_datetime, formatLang, is_html_empty, remove_accents

_logger = logging.getLogger(__name__)

MAX_PHOTO_SIZE = 15 * 1024 * 1024
# An enquiry that never becomes a rental does not need the data of the drivers for long.
DRAFT_DATA_DAYS = 90
IDENTITY_GROUP = 'myndaris_vehicle_rental.group_identity'
FUEL_LEVELS = [
    ('0', "Empty"), ('1', "1/8"), ('2', "1/4"), ('3', "3/8"), ('4', "1/2"), ('5', "5/8"), ('6', "3/4"),
    ('7', "7/8"), ('8', "Full"),
]
IBAN = re.compile(r'\b[A-Z]{2} ?\d{2}(?:[ ./-]?[A-Z0-9]){11,30}')
NUMBER_IN_GROUPS = re.compile(r'\d(?:[ ./-]{0,3}\d)+')
CARD_START = re.compile(r'2[2-7]|[3-6]')
# The tax ID of a person in Spain is their DNI or NIE.
PERSONAL_TAX_ID = re.compile(r'(ES)?(\d{8}|[KLMXYZ]\d{7})[A-Z]')
# What the customer signs: it cannot change without another signature.
SIGNED_FIELDS = {
    'partner_id', 'vehicle_id', 'date_start', 'pickup_location_id', 'rental_amount', 'km_included',
    'price_km', 'price_fuel', 'price_late_hour', 'deposit_amount',
}


class RentalBooking(models.Model):
    _name = 'myndaris.rental.booking'
    _description = "Vehicle Rental"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_start desc, id desc'
    _rec_names_search = ['name', 'partner_id.name', 'vehicle_id.license_plate']
    _check_company_auto = True

    def _default_date_start(self):
        return fields.Datetime.now().replace(minute=0, second=0) + timedelta(hours=1)

    def _default_location_id(self):
        return self.env['myndaris.rental.location']._get_default(self.env.company)

    name = fields.Char(
        string="Reference", required=True, readonly=True, copy=False, default="/", index='trigram')
    state = fields.Selection(
        selection=[
            ('draft', "Enquiry"),
            ('booked', "Booked"),
            ('out', "On Rent"),
            ('returned', "Returned"),
            ('cancelled', "Cancelled"),
        ],
        string="Status", required=True, readonly=True, copy=False, default='draft', index=True,
        tracking=True, group_expand=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    user_id = fields.Many2one(
        comodel_name='res.users', string="Attended by", tracking=True, index=True,
        default=lambda self: self.env.user, domain=[('share', '=', False)], check_company=True)
    partner_id = fields.Many2one(
        comodel_name='res.partner', string="Customer", required=True, index=True, tracking=True,
        check_company=True, ondelete='restrict',
        help="Person or company that rents the vehicle and receives the invoice.")
    partner_phone = fields.Char(related='partner_id.phone', string="Phone", readonly=False)
    partner_email = fields.Char(related='partner_id.email', string="Email", readonly=False)
    partner_is_company = fields.Boolean(
        string="The Customer Is a Company", compute='_compute_partner_is_company')

    # Dates and vehicle
    date_start = fields.Datetime(
        string="Pick-up", required=True, tracking=True, copy=False, default=_default_date_start)
    date_end = fields.Datetime(
        string="Return", required=True, tracking=True, copy=False,
        default=lambda self: self._default_date_start() + timedelta(days=1))
    pickup_location_id = fields.Many2one(
        comodel_name='myndaris.rental.location', string="Pick-up Place", required=True,
        default=_default_location_id, check_company=True, ondelete='restrict')
    return_location_id = fields.Many2one(
        comodel_name='myndaris.rental.location', string="Return Place", required=True,
        default=_default_location_id, check_company=True, ondelete='restrict')
    days = fields.Integer(
        string="Days", compute='_compute_days', store=True, precompute=True,
        help="Days of 24 hours that are charged. The grace minutes of the settings do not start "
             "another day.")
    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle', string="Vehicle", required=True, index=True, tracking=True,
        check_company=True, ondelete='restrict')
    available_vehicle_ids = fields.Many2many(
        comodel_name='fleet.vehicle', compute='_compute_available_vehicle_ids')
    availability_warning = fields.Char(compute='_compute_availability_warning')
    is_late = fields.Boolean(string="Late", compute='_compute_is_late')

    # Price
    rate_id = fields.Many2one(
        comodel_name='myndaris.rental.rate', string="Rate", compute='_compute_rate_id', store=True,
        readonly=False, precompute=True, check_company=True, ondelete='restrict')
    rental_amount = fields.Monetary(
        string="Rental Price", compute='_compute_rental_amount', store=True, readonly=False,
        precompute=True, tracking=True, copy=False,
        help="Calculated with the rate. You can write another price if you agree it with the customer.")
    price_details = fields.Char(
        string="Price by the Rate", compute='_compute_price_details', store=True, precompute=True)
    km_included = fields.Integer(
        string="Kilometres Included", compute='_compute_km_included', store=True, readonly=False,
        precompute=True, aggregator=None, copy=False, help="With 0, the kilometres are unlimited.")
    price_km = fields.Monetary(
        string="Price per Extra Kilometre", compute='_compute_price_km', store=True, readonly=False,
        precompute=True)
    price_fuel = fields.Monetary(
        string="Price per 1/8 of Fuel", compute='_compute_price_fuel', store=True, readonly=False,
        precompute=True)
    price_late_hour = fields.Monetary(
        string="Price per Hour Late", compute='_compute_price_late_hour', store=True, readonly=False,
        precompute=True)
    extra_ids = fields.One2many(
        comodel_name='myndaris.rental.charge', inverse_name='booking_id', string="Extras",
        domain=[('kind', '=', 'extra')], context={'default_kind': 'extra'}, copy=True)
    charge_ids = fields.One2many(
        comodel_name='myndaris.rental.charge', inverse_name='booking_id', string="Later Charges",
        domain=[('kind', '!=', 'extra')], copy=False)
    amount_untaxed = fields.Monetary(
        string="Untaxed Amount", compute='_compute_amounts', store=True)
    amount_tax = fields.Monetary(string="Taxes", compute='_compute_amounts', store=True)
    amount_total = fields.Monetary(string="Total", compute='_compute_amounts', store=True)
    rental_invoice_id = fields.Many2one(
        comodel_name='account.move', string="Invoice of the Rental", readonly=True, copy=False,
        index='btree_not_null', ondelete='set null')
    invoice_ids = fields.One2many(
        comodel_name='account.move', inverse_name='myndaris_rental_booking_id', string="Invoices")
    invoice_count = fields.Integer(
        string="Number of Invoices", compute='_compute_invoice_count', compute_sudo=True)
    is_rental_invoiced = fields.Boolean(
        string="Rental Invoiced", compute='_compute_to_invoice', store=True)
    to_invoice = fields.Boolean(string="To Invoice", compute='_compute_to_invoice', store=True)

    # Drivers
    person_ids = fields.One2many(
        comodel_name='myndaris.rental.person', inverse_name='booking_id', string="Drivers",
        copy=False, groups=IDENTITY_GROUP)
    driver_count = fields.Integer(
        string="Number of Drivers", compute='_compute_driver_warning', compute_sudo=True)
    driver_warning = fields.Text(
        string="Warnings about the Drivers", compute='_compute_driver_warning', compute_sudo=True)

    # Check-out and return
    date_out = fields.Datetime(string="Handed over on", copy=False)
    odometer_out = fields.Integer(string="Odometer on Check-out", aggregator=None, copy=False)
    odometer_unit = fields.Selection(related='vehicle_id.odometer_unit', string="Odometer Unit")
    last_odometer = fields.Float(related='vehicle_id.odometer', string="Last Known Odometer")
    fuel_out = fields.Selection(
        selection=FUEL_LEVELS, string="Fuel or Battery on Check-out", copy=False)
    notes_out = fields.Text(string="Notes on Check-out", copy=False)
    photo_out_ids = fields.Many2many(
        comodel_name='ir.attachment', relation='myndaris_rental_booking_photo_out_rel',
        column1='booking_id', column2='attachment_id', string="Photos on Check-out", copy=False)
    damage_out_ids = fields.One2many(
        comodel_name='myndaris.rental.damage', inverse_name='booking_id', domain=[('found', '=', 'out')],
        context={'default_found': 'out'}, string="Damages Found on Check-out", copy=False)
    known_damage_ids = fields.Many2many(
        comodel_name='myndaris.rental.damage', string="Known Damages",
        compute='_compute_known_damage_ids')
    date_in = fields.Datetime(string="Returned on", copy=False)
    odometer_in = fields.Integer(string="Odometer on Return", aggregator=None, copy=False)
    fuel_in = fields.Selection(
        selection=FUEL_LEVELS, string="Fuel or Battery on Return", copy=False)
    notes_in = fields.Text(string="Notes on Return", copy=False)
    photo_in_ids = fields.Many2many(
        comodel_name='ir.attachment', relation='myndaris_rental_booking_photo_in_rel',
        column1='booking_id', column2='attachment_id', string="Photos on Return", copy=False)
    damage_in_ids = fields.One2many(
        comodel_name='myndaris.rental.damage', inverse_name='booking_id', domain=[('found', '=', 'in')],
        context={'default_found': 'in'}, string="New Damages", copy=False)
    km_driven = fields.Integer(string="Distance Driven", compute='_compute_km_driven', store=True)
    return_preview = fields.Text(string="Charges", compute='_compute_return_preview')

    # Deposit: only a record. The money itself is not booked in the accounting.
    deposit_amount = fields.Monetary(
        string="Deposit", compute='_compute_deposit_amount', store=True, readonly=False,
        precompute=True)
    rate_deposit = fields.Monetary(related='rate_id.deposit', string="Deposit of the Rate")
    deposit_state = fields.Selection(
        selection=[
            ('pending', "To collect"),
            ('held', "Held"),
            ('returned', "Returned"),
            ('partial', "Partly returned"),
            ('kept', "Kept"),
        ],
        string="Deposit Status", required=True, readonly=True, copy=False, default='pending',
        tracking=True)
    deposit_method = fields.Selection(
        selection=[
            ('card', "Hold on a card"),
            ('cash', "Cash"),
            ('transfer', "Bank transfer"),
            ('other', "Other"),
        ],
        string="Deposit Method", default='card', copy=False)
    deposit_held_on = fields.Datetime(string="Deposit Held on", readonly=True, copy=False)
    deposit_returned = fields.Monetary(string="Deposit to Return", copy=False)
    deposit_returned_on = fields.Datetime(string="Deposit Returned on", readonly=True, copy=False)
    deposit_note = fields.Char(string="Reason for Keeping It", copy=False)

    # Payment data (Annex II, point 5.d, of Royal Decree 933/2021). Never the full card number.
    payment_type = fields.Selection(
        selection=[
            ('card', "Card"),
            ('cash', "Cash"),
            ('transfer', "Bank transfer"),
            ('platform', "Payment platform"),
            ('mobile', "Mobile payment"),
            ('other', "Other"),
        ],
        string="Payment Method", copy=False, groups=IDENTITY_GROUP)
    payment_reference = fields.Char(
        string="Payment Details", copy=False, groups=IDENTITY_GROUP,
        help="Type and last four digits of the card, bank account or number of the operation. Never "
             "write the full number of a card.")
    payment_holder = fields.Char(string="Paid by", copy=False, groups=IDENTITY_GROUP)
    payment_card_expiry = fields.Char(string="Card Expiry", copy=False, groups=IDENTITY_GROUP)
    payment_date = fields.Date(string="Payment Date", copy=False, groups=IDENTITY_GROUP)

    # Contract
    terms = fields.Html(string="Conditions", compute='_compute_terms', sanitize=False)
    signature = fields.Image(
        string="Customer's Signature", max_width=1024, max_height=1024, copy=False, attachment=True,
        groups=IDENTITY_GROUP)
    signed_by = fields.Char(string="Signed by", copy=False, groups=IDENTITY_GROUP)
    signed_on = fields.Datetime(string="Signed on", readonly=True, copy=False)
    signed_on_paper = fields.Boolean(string="Signed on Paper", readonly=True, copy=False)
    signed_contract = fields.Binary(
        string="Signed Contract", attachment=True, readonly=True, copy=False, groups=IDENTITY_GROUP)
    signed_contract_name = fields.Char(compute='_compute_signed_contract_name')
    signed_copy_missing = fields.Boolean(
        string="Signed Copy Missing", compute='_compute_signed_copy_missing', compute_sudo=True)

    # Spanish register
    spain_register = fields.Boolean(related='company_id.myndaris_rental_spain')
    communication_ids = fields.One2many(
        comodel_name='myndaris.rental.communication', inverse_name='booking_id',
        string="Communications", copy=False, groups=IDENTITY_GROUP)
    register_missing = fields.Text(
        string="Missing Data for the Register", compute='_compute_register_missing',
        groups=IDENTITY_GROUP)
    cancelled_on = fields.Datetime(string="Cancelled on", readonly=True, copy=False)
    data_deleted_on = fields.Date(string="Personal Data Deleted on", readonly=True, copy=False)

    # === COMPUTE METHODS === #

    @api.depends('name', 'partner_id')
    def _compute_display_name(self):
        for booking in self:
            booking.display_name = " · ".join(filter(None, (
                booking.name if booking.name != "/" else "", booking.partner_id.name)))

    def _is_price_frozen(self):
        """Whether the price has been signed or invoiced, and the changes go to other lines."""
        return bool(
            self.state not in ('draft', 'booked') or self.signed_on or self.is_rental_invoiced)

    def _count_days(self, start, end):
        if not start or not end or end <= start:
            return 1
        minutes = (end - start).total_seconds() / 60 - (self.company_id.myndaris_rental_grace or 0)
        return max(math.ceil(minutes / (24 * 60)), 1)

    @api.depends('date_start', 'date_end', 'company_id')
    def _compute_days(self):
        for booking in self:
            if booking._is_price_frozen() and booking.days:
                booking.days = booking.days
            else:
                booking.days = booking._count_days(booking.date_start, booking.date_end)

    @api.depends('vehicle_id')
    def _compute_rate_id(self):
        for booking in self:
            booking.rate_id = booking.vehicle_id.myndaris_rental_rate_id or booking.rate_id

    # Each field has its own method: a value given for one of them must not leave the others empty.
    @api.depends('rate_id', 'days', 'date_start', 'company_id')
    def _compute_rental_amount(self):
        for booking in self:
            price = booking._get_price_by_rate()
            booking.rental_amount = price[0] if price else booking.rental_amount

    @api.depends('rate_id', 'days', 'date_start', 'company_id')
    def _compute_price_details(self):
        for booking in self:
            price = booking._get_price_by_rate()
            booking.price_details = price[1] if price else booking.price_details

    def _get_price_by_rate(self):
        """Return the price and its explanation, or None if the rate does not decide it."""
        self.ensure_one()
        if self._is_price_frozen() or not self.rate_id or not self.date_start:
            return None
        return self.rate_id._get_price(self.days or 1, self._get_first_day(), self.company_id)

    @api.depends('rate_id', 'days')
    def _compute_km_included(self):
        for booking in self:
            if booking._is_price_frozen():
                booking.km_included = booking.km_included
            else:
                booking.km_included = booking.rate_id.km_day * (booking.days or 1)

    def _get_deciding_rate(self):
        """Return the rate if it still decides the conditions, or an empty record."""
        self.ensure_one()
        return self.env['myndaris.rental.rate'] if self._is_price_frozen() else self.rate_id

    @api.depends('rate_id')
    def _compute_price_km(self):
        for booking in self:
            rate = booking._get_deciding_rate()
            booking.price_km = rate.price_km if rate else booking.price_km

    @api.depends('rate_id')
    def _compute_price_fuel(self):
        for booking in self:
            rate = booking._get_deciding_rate()
            booking.price_fuel = rate.price_fuel if rate else booking.price_fuel

    @api.depends('rate_id')
    def _compute_price_late_hour(self):
        for booking in self:
            rate = booking._get_deciding_rate()
            booking.price_late_hour = rate.price_late_hour if rate else booking.price_late_hour

    @api.depends('rate_id')
    def _compute_deposit_amount(self):
        for booking in self:
            rate = booking._get_deciding_rate()
            # The amount that has already been received does not change with the rate.
            booking.deposit_amount = rate.deposit if rate and booking.deposit_state == 'pending' \
                else booking.deposit_amount

    @api.depends(
        'rental_amount', 'rate_id', 'partner_id', 'extra_ids.amount', 'extra_ids.product_id',
        'charge_ids.amount', 'charge_ids.product_id')
    def _compute_amounts(self):
        for booking in self:
            untaxed = total = 0.0
            for line in booking._get_price_lines():
                taxes = line['taxes'].compute_all(
                    line['price_unit'], currency=booking.currency_id, quantity=line['quantity'],
                    product=line['product'], partner=booking.partner_id)
                untaxed += taxes['total_excluded']
                total += taxes['total_included']
            booking.amount_untaxed = untaxed
            booking.amount_total = total
            booking.amount_tax = total - untaxed

    @api.depends('partner_id.is_company', 'partner_id.vat')
    def _compute_partner_is_company(self):
        """A contact with the tax ID of a person is not a company, whatever its card says."""
        for booking in self:
            tax_id = re.sub(r'[\s./-]', '', booking.partner_id.vat or '').upper()
            booking.partner_is_company = (
                booking.partner_id.is_company and not PERSONAL_TAX_ID.fullmatch(tax_id))

    @api.depends('invoice_ids')
    def _compute_invoice_count(self):
        for booking in self:
            booking.invoice_count = len(booking.invoice_ids)

    @api.depends(
        'state', 'rental_amount', 'rental_invoice_id.state', 'rental_invoice_id.payment_state',
        'extra_ids.amount', 'extra_ids.invoice_id.state', 'extra_ids.invoice_id.payment_state',
        'charge_ids.amount', 'charge_ids.invoice_id.state', 'charge_ids.invoice_id.payment_state')
    def _compute_to_invoice(self):
        for booking in self:
            invoiced = booking.rental_invoice_id._is_active_myndaris_rental_invoice()
            booking.is_rental_invoiced = invoiced
            booking.to_invoice = booking.state in ('booked', 'out', 'returned') and bool(
                (booking.rental_amount and not invoiced)
                or (booking.extra_ids | booking.charge_ids).filtered(
                    lambda charge: charge.amount
                    and not charge.invoice_id._is_active_myndaris_rental_invoice()))

    @api.depends('date_start', 'date_end', 'company_id')
    def _compute_available_vehicle_ids(self):
        for booking in self:
            vehicles = self.env['fleet.vehicle'].search([
                ('myndaris_rental_ok', '=', True),
                ('company_id', 'in', (booking.company_id.id, False)),
            ])
            booking.available_vehicle_ids = vehicles - booking._get_busy_vehicles(vehicles)

    @api.depends('date_start', 'date_end', 'vehicle_id', 'state')
    def _compute_availability_warning(self):
        for booking in self:
            booking.availability_warning = (
                booking.state in ('draft', 'booked') and booking.vehicle_id
                and booking._get_conflict_text()) or False

    @api.depends('state', 'date_end')
    def _compute_is_late(self):
        now = fields.Datetime.now()
        for booking in self:
            booking.is_late = (
                booking.state == 'out' and bool(booking.date_end) and booking.date_end < now)

    @api.depends(
        'date_start', 'date_end', 'rate_id', 'person_ids.role', 'person_ids.birth_date',
        'person_ids.licence_expiry', 'person_ids.licence_date', 'person_ids.licence_number')
    def _compute_driver_warning(self):
        for booking in self:
            drivers = booking.person_ids.filtered(lambda person: person.role != 'renter')
            booking.driver_count = len(drivers)
            booking.driver_warning = "\n".join(
                drivers.mapped(lambda driver: driver.licence_warning or "")).strip() or False

    @api.depends('vehicle_id', 'date_out', 'damage_out_ids')
    def _compute_known_damage_ids(self):
        """The damages that the vehicle already had when it was handed over."""
        for booking in self:
            day = booking._to_local(booking.date_out or fields.Datetime.now()).date()
            damages = self.env['myndaris.rental.damage'].search([
                ('vehicle_id', '=', booking.vehicle_id._origin.id),
                ('date', '<=', day),
                '|', ('repaired', '=', False), ('repaired_on', '>', day),
            ])
            booking.known_damage_ids = damages.filtered(
                lambda damage: damage.found != 'in' or damage.booking_id != booking._origin)

    @api.depends('odometer_out', 'odometer_in')
    def _compute_km_driven(self):
        for booking in self:
            booking.km_driven = max(booking.odometer_in - booking.odometer_out, 0) \
                if booking.odometer_in else 0

    @api.depends(
        'odometer_out', 'odometer_in', 'fuel_out', 'fuel_in', 'date_in', 'date_end', 'km_included',
        'price_km', 'price_fuel', 'price_late_hour', 'damage_in_ids.amount')
    def _compute_return_preview(self):
        for booking in self:
            charges = booking._get_return_charges()
            total = sum(charge['quantity'] * charge['price_unit'] for charge in charges)
            lines = [
                f"{charge['name']}: {booking._format_money(charge['quantity'] * charge['price_unit'])}"
                for charge in charges]
            if len(lines) > 1:
                lines.append(self.env._("Total: %s", booking._format_money(total)))
            booking.return_preview = "\n".join(lines) or self.env._("No extra charges.")

    @api.depends('company_id.myndaris_rental_terms', 'partner_id.lang')
    @api.depends_context('lang')
    def _compute_terms(self):
        for booking in self:
            lang = booking.partner_id.lang or self.env.lang
            company = booking.company_id.sudo().with_context(lang=lang)
            if is_html_empty(company.myndaris_rental_terms):
                booking.terms = self.with_context(lang=lang)._render_standard_terms(company)
            else:
                booking.terms = company.myndaris_rental_terms

    @api.depends('name')
    def _compute_signed_contract_name(self):
        for booking in self:
            booking.signed_contract_name = self.env._(
                "Contract %s.pdf", (booking.name or "").replace("/", "-"))

    @api.depends('signed_on', 'signed_on_paper', 'signed_contract', 'data_deleted_on')
    def _compute_signed_copy_missing(self):
        for booking in self:
            booking.signed_copy_missing = bool(
                booking.signed_on and not booking.signed_on_paper and not booking.signed_contract
                and not booking.data_deleted_on)

    @api.depends(
        'person_ids', 'person_ids.register_missing', 'partner_id', 'vehicle_id', 'payment_type',
        'signed_on')
    def _compute_register_missing(self):
        """List what Annex II of Royal Decree 933/2021 asks for and is still empty."""
        for booking in self:
            booking.register_missing = "\n".join(booking._get_register_missing()) or False

    # === CONSTRAINTS === #

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for booking in self:
            if booking.date_end <= booking.date_start:
                raise ValidationError(self.env._("The return must be later than the pick-up."))

    @api.constrains('vehicle_id', 'date_start', 'date_end', 'state')
    def _check_availability(self):
        confirmed = self.filtered(lambda booking: booking.state in ('booked', 'out'))
        confirmed.vehicle_id._lock_myndaris_rental()
        for booking in confirmed:
            conflict = booking._get_conflict_text()
            if conflict:
                raise ValidationError(conflict)

    @api.constrains('odometer_out', 'odometer_in', 'date_out', 'date_in')
    def _check_return(self):
        for booking in self:
            if min(booking.odometer_out, booking.odometer_in) < 0:
                raise ValidationError(self.env._("The odometer cannot be negative."))
            if booking.odometer_in and booking.odometer_in < booking.odometer_out:
                raise ValidationError(self.env._(
                    "The odometer on return cannot be lower than on check-out (%s).",
                    booking.odometer_out))
            if booking.date_in and booking.date_out and booking.date_in < booking.date_out:
                raise ValidationError(self.env._(
                    "The vehicle cannot come back before it is handed over."))

    @api.constrains('deposit_amount', 'deposit_returned', 'rental_amount', 'km_included')
    def _check_amounts(self):
        for booking in self:
            if min(booking.deposit_amount, booking.rental_amount, booking.km_included) < 0:
                raise ValidationError(self.env._(
                    "The price, the kilometres and the deposit cannot be negative."))
            if not 0 <= booking.deposit_returned <= booking.deposit_amount:
                raise ValidationError(self.env._(
                    "The amount to return must be between 0 and the deposit."))

    @api.constrains('payment_reference')
    def _check_payment_reference(self):
        for booking in self:
            if self._has_card_number(booking.payment_reference or ''):
                raise ValidationError(self.env._(
                    "Do not store the full number of a card. Write only its type and the last four "
                    "digits, for example: Visa 1234."))

    @api.model
    def _has_card_number(self, text):
        """Tell the full number of a card from the other numbers of a payment, such as an IBAN."""
        def remove_iban(match):
            code = re.sub(r'[^A-Z0-9]', '', match[0])
            for length in range(15, len(code) + 1):
                if iban.is_valid(code[:length], check_country=False):
                    return re.sub(r'^(?:[ ./-]?[A-Z0-9]){%d}' % length, '', match[0])
            return match[0]

        for group in NUMBER_IN_GROUPS.findall(IBAN.sub(remove_iban, text.upper())):
            number = ''
            # The expiry date can be written after the number of the card.
            for digits in re.split(r'\D+', group):
                number += digits
                if 13 <= len(number) <= 19 and CARD_START.match(number) and luhn.is_valid(number):
                    return True
        return False

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', "/") == "/":
                company_id = vals.get('company_id') or self.env.company.id
                vals['name'] = self.env['ir.sequence'].with_company(company_id).next_by_code(
                    'myndaris.rental.booking', sequence_date=fields.Date.context_today(self)) or "/"
        bookings = super().create(vals_list)
        bookings._link_photos()
        return bookings

    def write(self, vals):
        for booking in self:
            locked = SIGNED_FIELDS if booking.state == 'out' else SIGNED_FIELDS | {'date_end'}
            if locked & set(vals):
                booking._check_not_signed()
        old_days = {
            booking: booking._count_days(booking.date_start, booking.date_end)
            for booking in self if 'date_end' in vals and booking._is_price_frozen()
        }
        photo_fields = [name for name in ('photo_out_ids', 'photo_in_ids') if name in vals]
        old_photos = self._get_photos() if photo_fields else None
        res = super().write(vals)
        if photo_fields:
            self._link_photos()
            (old_photos - self._get_photos()).unlink()
        for booking, days in old_days.items():
            booking._update_extension(days)
        return res

    def _check_not_signed(self):
        for booking in self:
            if booking.signed_on and booking.state in ('booked', 'out'):
                raise UserError(self.env._(
                    "The contract %s is already signed. Use \"Change Contract\" first, and let the "
                    "customer sign it again.", booking.name))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_real(self):
        # sudo: the front desk may not have access to the register or to the invoices.
        for booking in self.sudo():
            if booking.state not in ('draft', 'cancelled') or booking.invoice_ids:
                raise UserError(self.env._("Only enquiries can be deleted. Cancel the rental instead."))
            if booking.deposit_state == 'held':
                raise UserError(self.env._(
                    "You are still holding the deposit of %s. Return it first.", booking.name))
            if booking.communication_ids and not booking.data_deleted_on:
                raise UserError(self.env._(
                    "%s is part of the Spanish register. Its personal data is deleted automatically "
                    "at the end of the retention period.", booking.name))

    def unlink(self):
        photos = self._get_photos()
        res = super().unlink()
        photos.exists().unlink()
        return res

    def _get_photos(self):
        return self.photo_out_ids | self.photo_in_ids

    def _link_photos(self):
        """Attach the photos to the rental, which also decides who can see them."""
        for booking in self:
            for photo in booking._get_photos():
                if photo.res_model != self._name or photo.res_id not in (0, booking.id):
                    raise UserError(self.env._("Upload the photos again from this rental."))
                mimetype = photo.mimetype or ''
                if not mimetype.startswith('image/') or 'svg' in mimetype:
                    raise UserError(self.env._(
                        "%s is not a photo. Use JPG, PNG or WEBP images.", photo.name))
                if photo.file_size > MAX_PHOTO_SIZE:
                    raise UserError(self.env._(
                        "The photo %s is too big (15 MB at most).", photo.name))
                if not photo.res_id:
                    photo.res_id = booking.id

    # === AVAILABILITY === #

    @api.model
    def _get_overlapping(self, vehicles, start, end, margin, exclude=None):
        """Return the confirmed rentals of some vehicles between two moments.

        :param int margin: minutes to leave free before and after each rental
        """
        margin = timedelta(minutes=margin)
        busy_until = [('date_end', '>', start - margin)]
        if start <= fields.Datetime.now():
            # A vehicle that has not come back is not free yet, whatever the contract says.
            busy_until = ['|', ('state', '=', 'out')] + busy_until
        # sudo: a vehicle shared between companies can be on rent in another one.
        return self.sudo().search([
            ('vehicle_id', 'in', vehicles.ids),
            ('state', 'in', ('booked', 'out')),
            ('id', 'not in', exclude.ids if exclude else []),
            ('date_start', '<', end + margin),
        ] + busy_until)

    def _get_blocks(self, vehicles):
        return self.env['myndaris.rental.block'].sudo().search([
            ('vehicle_id', 'in', vehicles.ids),
            ('date_start', '<', self.date_end),
            ('date_end', '>', self.date_start),
        ])

    def _get_busy_vehicles(self, vehicles):
        self.ensure_one()
        vehicles = vehicles._origin
        if not vehicles or not self.date_start or not self.date_end or self.date_end <= self.date_start:
            return vehicles.browse()
        overlapping = self._get_overlapping(
            vehicles, self.date_start, self.date_end, self.company_id.myndaris_rental_turnaround,
            exclude=self._origin)
        busy = overlapping.vehicle_id | self._get_blocks(vehicles).vehicle_id
        return vehicles.browse(busy.ids)

    def _get_conflict_text(self):
        """Explain why the vehicle is not free, or return an empty text."""
        self.ensure_one()
        vehicle = self.vehicle_id._origin
        if not self.date_start or not self.date_end or self.date_end <= self.date_start:
            return ""
        other = self._get_overlapping(
            vehicle, self.date_start, self.date_end, self.company_id.myndaris_rental_turnaround,
            exclude=self._origin)[:1]
        if other:
            return self.env._(
                "%(vehicle)s is not free: rental %(rental)s, from %(start)s to %(end)s. There must be "
                "%(minutes)s minutes between two rentals.",
                vehicle=vehicle.license_plate or vehicle.name, rental=other.name,
                start=self._format_moment(other.date_start), end=self._format_moment(other.date_end),
                minutes=self.company_id.myndaris_rental_turnaround)
        block = self._get_blocks(vehicle)[:1]
        if block:
            return self.env._(
                "%(vehicle)s is out of service from %(start)s to %(end)s: %(reason)s.",
                vehicle=vehicle.license_plate or vehicle.name, reason=block.reason,
                start=self._format_moment(block.date_start), end=self._format_moment(block.date_end))
        return ""

    # === FORMATS === #

    def _in_customer_lang(self):
        """Return the rental with the language of its documents."""
        self.ensure_one()
        return self.with_context(lang=self.partner_id.lang or self.env.lang)

    def _get_first_day(self):
        """Return the day of the pick-up, where the seasons start to count."""
        return self._to_local(self.date_start).date()

    def _to_local(self, moment):
        """Return a naive date and time in the time zone of the user, or else of the company."""
        timezone = self.env.context.get('tz') or self.env.user.tz or self.company_id.partner_id.tz
        return fields.Datetime.context_timestamp(
            self.with_context(tz=timezone or 'UTC'), moment).replace(tzinfo=None)

    def _format_moment(self, moment):
        timezone = self.env.context.get('tz') or self.env.user.tz or self.company_id.partner_id.tz
        return format_datetime(self.env, moment, tz=timezone or 'UTC', dt_format='short')

    def _format_money(self, amount):
        return formatLang(self.env, amount, currency_obj=self.currency_id)

    def _format_distance(self, distance):
        unit = dict(self._fields['odometer_unit']._description_selection(self.env)).get(
            self.odometer_unit) or 'km'
        return f"{formatLang(self.env, distance, digits=0)} {unit}"

    def _get_label(self, name):
        return dict(self._fields[name]._description_selection(self.env)).get(self[name], "")

    @api.model
    def _render_standard_terms(self, company):
        return self.env['ir.qweb']._render(
            'myndaris_vehicle_rental.standard_terms', {'company': company.sudo()})

    # === WORKFLOW === #

    def _check_state(self, *states):
        for booking in self:
            if booking.state not in states:
                raise UserError(self.env._(
                    "The rental %(rental)s is in the status \"%(status)s\" and this step is not "
                    "possible.", rental=booking.name, status=booking._get_label('state')))

    def _open_dialog(self, title, view):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': title,
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref(f'myndaris_vehicle_rental.{view}').id, 'form')],
            'target': 'new',
        }

    def action_book(self):
        self._check_state('draft')
        for booking in self:
            if not booking.rate_id:
                raise UserError(self.env._(
                    "Choose the rate of %s before you confirm it: the price, the kilometres and the "
                    "deposit depend on it.", booking.name))
        self.state = 'booked'
        self._add_communications('booking', fields.Datetime.now())

    def action_cancel(self):
        self._check_state('draft', 'booked')
        if any(booking.is_rental_invoiced for booking in self):
            raise UserError(self.env._(
                "This rental has an invoice. Cancel or credit it before you cancel the rental."))
        now = fields.Datetime.now()
        booked = self.filtered(lambda booking: booking.state == 'booked')
        self.write({'state': 'cancelled', 'cancelled_on': now})
        booked._add_communications('cancellation', now)

    def action_draft(self):
        self._check_state('cancelled')
        if any(booking.data_deleted_on for booking in self):
            raise UserError(self.env._("The personal data of this rental is already deleted."))
        self.write({'state': 'draft', 'cancelled_on': False})

    def action_check_out(self):
        """Open the window of the check-out with what is already known."""
        self._check_state('booked')
        previous = self.search([
            ('vehicle_id', '=', self.vehicle_id.id), ('state', '=', 'returned')],
            order='date_in desc', limit=1)
        self.write({
            'date_out': fields.Datetime.now(),
            'odometer_out': self.odometer_out or int(self.vehicle_id.odometer),
            'fuel_out': self.fuel_out or previous.fuel_in or '8',
        })
        return self._open_dialog(self.env._("Check Out"), 'rental_booking_view_form_check_out')

    def action_confirm_check_out(self):
        self.ensure_one()
        self._check_state('booked')
        if not self.odometer_out or not self.fuel_out or not self.date_out:
            raise UserError(self.env._("Write the date, the odometer and the fuel level."))
        # sudo: a vehicle shared between companies can be on rent in another one.
        other = self.sudo().search([
            ('vehicle_id', '=', self.vehicle_id.id), ('state', '=', 'out')], limit=1)
        if other:
            raise UserError(self.env._(
                "The vehicle has not come back from the rental %s yet. Register its return first, or "
                "choose another vehicle.", other.name))
        self.state = 'out'
        self._log_odometer(self.odometer_out)
        self._add_communications('start', self.date_out)
        return {'type': 'ir.actions.act_window_close'}

    def action_confirm_check_out_and_sign(self):
        self.action_confirm_check_out()
        return self.action_open_signature()

    def action_check_in(self):
        """Open the window of the return with what is already known."""
        self._check_state('out')
        self.write({
            'date_in': max(fields.Datetime.now(), self.date_out or self.date_start),
            'fuel_in': self.fuel_in or self.fuel_out,
        })
        return self._open_dialog(self.env._("Return"), 'rental_booking_view_form_check_in')

    def action_confirm_check_in(self):
        self.ensure_one()
        self._check_state('out')
        if not self.odometer_in or not self.fuel_in or not self.date_in:
            raise UserError(self.env._("Write the date, the odometer and the fuel level."))
        self.state = 'returned'
        self._log_odometer(self.odometer_in)
        self.action_update_return_charges()
        return {'type': 'ir.actions.act_window_close'}

    def action_step_back(self):
        """Undo the last step, for the mistakes."""
        self.ensure_one()
        self._check_state('booked', 'out', 'returned')
        if self.state == 'returned':
            self._get_automatic_charges().unlink()
            self.write({'state': 'out', 'date_in': False, 'odometer_in': 0})
        elif self.state == 'out':
            self._remove_communications('start')
            self.write({'state': 'booked', 'date_out': False})
        else:
            if self.signed_on or self.is_rental_invoiced:
                raise UserError(self.env._(
                    "This rental has a signed contract or an invoice. Change the contract or cancel "
                    "the invoice first."))
            self._remove_communications('booking')
            self.state = 'draft'

    def _log_odometer(self, value):
        """Write the reading in Fleet, which keeps the history of each vehicle."""
        self.ensure_one()
        if value > self.vehicle_id.odometer:
            # sudo: the front desk can read the vehicles, but not change them.
            self.env['fleet.vehicle.odometer'].sudo().create({
                'vehicle_id': self.vehicle_id.id,
                'value': value,
                'date': fields.Date.context_today(self),
            })

    # === PRICE === #

    def _update_extension(self, old_days):
        """Charge the days added after signing or invoicing the rental, also in the extras per day."""
        self.ensure_one()
        new_days = self._count_days(self.date_start, self.date_end)
        old_added, added = max(old_days - self.days, 0), max(new_days - self.days, 0)
        if added == old_added:
            return
        if self.km_included:
            super().write({
                'km_included': self.km_included + (added - old_added) * self.rate_id.km_day})
        extensions = self.charge_ids.filtered(
            lambda charge: charge.automatic and charge.kind == 'extension')
        invoiced = extensions.filtered('is_invoiced')
        (extensions - invoiced).unlink()
        self.env['myndaris.rental.charge'].create([
            {'booking_id': self.id, 'kind': 'extension', 'automatic': True, **charge}
            for charge in self._in_customer_lang()._get_extension_charges(added, invoiced)])

    def _get_extension_charges(self, added, invoiced):
        """Return the values of the charges for some days more than the ones of the contract.

        :param int added: number of days
        :param invoiced: charges of other extensions of this rental that are already on an invoice
        """
        self.ensure_one()
        _ = self.env._
        charges = []
        if self.rate_id:
            first_day = self._get_first_day()
            price = self.rate_id._get_price(self.days + added, first_day, self.company_id)[0] \
                - self.rate_id._get_price(self.days, first_day, self.company_id)[0] \
                - sum(invoiced.filtered(lambda charge: not charge.extended_id).mapped('amount'))
            if price > 0:
                charges.append({
                    'name': _("Extension: %(days)s day(s) more, until %(date)s", days=added,
                              date=self._format_moment(self.date_end)),
                    'price_unit': price,
                    'product_id': self.rate_id.product_id.id,
                })
        for extra in self.extra_ids.filtered(lambda charge: charge.extra_id.charge_by == 'day'):
            days = extra.extra_id._get_charged_days(self.days + added) - extra.days
            quantity = extra.quantity * days - sum(
                invoiced.filtered(lambda charge: charge.extended_id.id == extra.id).mapped('quantity'))
            if quantity > 0 and extra.price_unit > 0:
                charges.append({
                    'name': _("Extension of %(extra)s: %(days)s day(s) more", extra=extra._get_text(),
                              days=days),
                    'quantity': quantity,
                    'price_unit': extra.price_unit,
                    'product_id': extra.product_id.id,
                    'extended_id': extra.id,
                })
        return charges

    def _get_return_charges(self):
        """Compare the return with the contract. Return the values of the charges."""
        self.ensure_one()
        _ = self.env._
        charges = []

        def add(kind, name, quantity, price_unit, **values):
            if quantity > 0 and price_unit > 0:
                charges.append({
                    'kind': kind, 'name': name, 'quantity': quantity, 'price_unit': price_unit, **values})

        if self.odometer_in and self.km_included:
            extra = self.odometer_in - self.odometer_out - self.km_included
            add('km', _(
                "Extra distance: %(extra)s over the %(included)s included",
                extra=self._format_distance(max(extra, 0)),
                included=self._format_distance(self.km_included)), extra, self.price_km)
        if self.fuel_in and self.fuel_out:
            add('fuel', _(
                "Fuel or battery: from %(before)s to %(after)s", before=self._get_label('fuel_out'),
                after=self._get_label('fuel_in')),
                int(self.fuel_out) - int(self.fuel_in), self.price_fuel)
        if self.date_in and self.date_end:
            minutes = (self.date_in - self.date_end).total_seconds() / 60
            if minutes > self.company_id.myndaris_rental_grace:
                hours = math.ceil(minutes / 60)
                quantity, price = hours, self.price_late_hour
                limit = self.rate_id.price_day
                full_days, rest = divmod(hours, 24)
                if limit and (full_days or rest * price > limit) and price:
                    quantity, price = 1, full_days * min(limit, 24 * price) + min(rest * price, limit)
                add('late', _("Delay: %s hour(s)", hours), quantity, price)
        for damage in self.damage_in_ids:
            add('damage', _("Damage: %s", damage._get_text()), 1, damage.amount,
                damage_id=damage._origin.id)
        return charges

    def _get_automatic_charges(self):
        """Return the charges calculated on the return, without the ones written by hand."""
        return self.charge_ids.filtered(
            lambda charge: charge.automatic and charge.kind != 'extension')

    def action_update_return_charges(self):
        """Write again the charges that come from the return. The manual ones stay."""
        self.ensure_one()
        self._check_state('returned')
        automatic = self._get_automatic_charges()
        if any(automatic.mapped('is_invoiced')):
            raise UserError(self.env._(
                "The charges of the return are already on an invoice. Add other charges by hand."))
        automatic.unlink()
        self.env['myndaris.rental.charge'].create([
            {'booking_id': self.id, 'automatic': True, **charge}
            for charge in self._in_customer_lang()._get_return_charges()])

    def _get_taxes(self, product):
        """Return the taxes that the invoice will have."""
        self.ensure_one()
        company = self.company_id
        taxes = product.sudo().taxes_id._filter_taxes_by_company(company)
        position = self.env['account.fiscal.position'].sudo().with_company(company)._get_fiscal_position(
            self.partner_id) if self.partner_id else self.env['account.fiscal.position']
        return position.map_tax(taxes) if position else taxes

    def _get_price_lines(self, pending_only=False):
        """Return the rental, the extras and the later charges with what an invoice line needs."""
        self.ensure_one()
        lines = []
        if self.rental_amount and not (pending_only and self.is_rental_invoiced):
            product = self.rate_id.product_id or self.env.ref(
                'myndaris_vehicle_rental.product_rental', raise_if_not_found=False)
            lines.append({
                'name': self.env._(
                    "Rental %(rental)s: %(vehicle)s, from %(start)s to %(end)s", rental=self.name,
                    vehicle=self._get_vehicle_text(), start=self._format_moment(self.date_start),
                    end=self._format_moment(self.date_end)) if pending_only else "",
                'product': product,
                'quantity': 1,
                'price_unit': self.rental_amount,
                'charge': None,
            })
        for charge in self.extra_ids | self.charge_ids:
            if charge.amount and not (pending_only and charge.is_invoiced):
                name = charge._get_text() if pending_only else ""
                if name and charge.extra_id.charge_by == 'day':
                    name = self.env._("%(name)s, %(days)s day(s)", name=name, days=charge.days)
                lines.append({
                    'name': name,
                    'product': charge.product_id,
                    'quantity': charge.quantity * charge.days,
                    'price_unit': charge.price_unit,
                    'charge': charge,
                })
        for line in lines:
            line['taxes'] = self._get_taxes(line['product'])
        return lines

    def _get_vehicle_text(self):
        """Return for example "1234 BBB, Aurelia One"."""
        self.ensure_one()
        vehicle = self.vehicle_id
        model = " ".join(filter(None, (vehicle.brand_id.name, vehicle.model_id.name)))
        return ", ".join(filter(None, (vehicle.license_plate, model)))

    def action_create_invoice(self):
        """Create a draft invoice with everything that is not on another one yet."""
        moves = self.env['account.move']
        for booking in self:
            booking._check_state('booked', 'out', 'returned')
            booking = booking._in_customer_lang()
            lines = booking._get_price_lines(pending_only=True)
            if not lines:
                raise UserError(self.env._("There is nothing to invoice in %s.", booking.name))
            invoice_partner = self.env['res.partner'].browse(
                booking.partner_id.address_get(['invoice'])['invoice'])
            move = self.env['account.move'].with_company(booking.company_id).create({
                'move_type': 'out_invoice',
                'partner_id': invoice_partner.id,
                'company_id': booking.company_id.id,
                'currency_id': booking.currency_id.id,
                'invoice_origin': booking.name,
                'invoice_user_id': booking.user_id.id,
                'myndaris_rental_booking_id': booking.id,
                'invoice_line_ids': [Command.create({
                    'name': line['name'],
                    'product_id': line['product'].id,
                    'quantity': line['quantity'],
                    'price_unit': line['price_unit'],
                    'tax_ids': [Command.set(line['taxes'].ids)],
                }) for line in lines],
            })
            for line in lines:
                if line['charge'] is None:
                    booking.rental_invoice_id = move
                else:
                    line['charge'].invoice_id = move
            moves |= move
        return self._get_invoice_action(moves)

    def action_view_invoices(self):
        return self._get_invoice_action(self.invoice_ids)

    def _get_invoice_action(self, moves):
        action = {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', moves.ids)],
            'context': {'create': False},
            'name': self.env._("Invoices"),
        }
        if len(moves) == 1:
            action.update(view_mode='form', res_id=moves.id)
        return action

    # === DEPOSIT === #

    def action_deposit_held(self):
        for booking in self:
            if booking.deposit_state != 'pending' or not booking.deposit_amount:
                raise UserError(self.env._("There is no deposit to collect in %s.", booking.name))
        self.write({'deposit_state': 'held', 'deposit_held_on': fields.Datetime.now()})

    def action_deposit_held_and_check_out(self):
        """Collect the deposit from the window of the check-out and go on with it."""
        self.ensure_one()
        self.action_deposit_held()
        return self._open_dialog(self.env._("Check Out"), 'rental_booking_view_form_check_out')

    def action_deposit_return(self):
        self.ensure_one()
        if self.deposit_state != 'held':
            raise UserError(self.env._("You are not holding a deposit for this rental."))
        self.deposit_returned = self.deposit_amount
        return self._open_dialog(self.env._("Return the Deposit"), 'rental_booking_view_form_deposit')

    def action_confirm_deposit_return(self):
        self.ensure_one()
        if self.deposit_state != 'held':
            raise UserError(self.env._("You are not holding a deposit for this rental."))
        if self.currency_id.compare_amounts(self.deposit_returned, self.deposit_amount) == 0:
            state = 'returned'
        else:
            if not self.deposit_note:
                raise UserError(self.env._("Write why you keep part of the deposit."))
            state = 'partial' if self.deposit_returned else 'kept'
        self.write({'deposit_state': state, 'deposit_returned_on': fields.Datetime.now()})
        return {'type': 'ir.actions.act_window_close'}

    # === CONTRACT === #

    def action_open_signature(self):
        self._check_state('booked', 'out')
        if self.signed_on:
            raise UserError(self.env._("The contract is already signed."))
        if not self.person_ids.filtered(lambda person: person.role == 'main'):
            raise UserError(self.env._("Add the main driver before signing the contract."))
        if not self.signed_by:
            self.signed_by = self._get_renter_name()
        return self._open_dialog(self.env._("Contract %s", self.name), 'rental_booking_view_form_sign')

    def action_sign(self):
        """Keep the date of the signature and a copy of the contract as the customer has seen it."""
        self.ensure_one()
        self._check_state('booked', 'out')
        if self.signed_on:
            raise UserError(self.env._("The contract is already signed."))
        if not self.signature or not self.signed_by:
            raise UserError(self.env._("The name and the signature of the customer are missing."))
        self.signed_on = fields.Datetime.now()
        self._store_signed_contract()
        return {'type': 'ir.actions.act_window_close'}

    def action_sign_on_paper(self):
        self.ensure_one()
        self._check_state('booked', 'out')
        self.write({'signature': False, 'signed_on': fields.Datetime.now(), 'signed_on_paper': True})
        return {'type': 'ir.actions.act_window_close'}

    def action_change_contract(self):
        """Remove the signature, to correct the contract and sign it again."""
        self.ensure_one()
        self._check_state('booked', 'out')
        self.write({
            'signature': False, 'signed_by': False, 'signed_on': False, 'signed_on_paper': False,
            'signed_contract': False,
        })
        self.message_post(body=self.env._(
            "The signature has been removed to change the contract. The customer has to sign it again."))

    def _get_contract_pdf(self):
        """Return the contract in PDF, or ``None`` if this server cannot make it."""
        self.ensure_one()
        try:
            content, extension = self.env['ir.actions.report']._render_qweb_pdf(
                'myndaris_vehicle_rental.action_report_rental_contract', self.ids)
        except UserError:
            _logger.warning("The PDF of the rental contract %s could not be made.", self.name)
            return None
        return content if extension == 'pdf' else None

    def _store_signed_contract(self):
        content = self._get_contract_pdf()
        if content:
            self.signed_contract = BinaryBytes(content)

    def action_store_signed_contract(self):
        """Make the copy of the contract that could not be made when the customer signed it."""
        self.ensure_one()
        if self.signed_copy_missing:
            self._store_signed_contract()
            if not self.signed_contract:
                raise UserError(self.env._("The PDF of the contract could not be made."))

    def action_print_contract(self):
        """Download the copy that the customer signed, or the contract to sign on paper."""
        self.ensure_one()
        if self.signed_contract:
            return {
                'type': 'ir.actions.act_url',
                'url': f'/web/content/{self._name}/{self.id}/signed_contract'
                       '?filename_field=signed_contract_name&download=true',
                'target': 'download',
            }
        return self.env.ref(
            'myndaris_vehicle_rental.action_report_rental_contract').report_action(self)

    def action_print_return(self):
        return self.env.ref(
            'myndaris_vehicle_rental.action_report_rental_return').report_action(self)

    def action_send_confirmation(self):
        """Open the email of the booking, which has no data of the drivers."""
        self.ensure_one()
        template = self.env.ref(
            'myndaris_vehicle_rental.mail_template_rental_confirmation', raise_if_not_found=False)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'default_model': self._name,
                'default_res_ids': self.ids,
                'default_template_id': template.id if template else False,
                'default_composition_mode': 'comment',
                'default_email_layout_xmlid': 'mail.mail_notification_light',
                'force_email': True,
            },
        }

    def action_send_contract(self):
        """Email the signed contract to the customer, and only to the customer.

        It does not go through the chatter, where the people without access to the identity data could
        open the PDF.
        """
        self.ensure_one()
        template = self.env.ref(
            'myndaris_vehicle_rental.mail_template_rental_contract', raise_if_not_found=False)
        if not template:
            raise UserError(self.env._("The email template of the contract has been deleted."))
        if not self.signed_on or self.signed_on_paper:
            raise UserError(self.env._("Only the contracts signed on the screen can be sent."))
        if not self.partner_email:
            raise UserError(self.env._("%s has no email address.", self.partner_id.name))
        if not self.signed_contract:
            self._store_signed_contract()
        content = self._get_signed_contract_bytes()
        if not content:
            raise UserError(self.env._("The PDF of the contract could not be made."))
        attachment = self.env['ir.attachment'].sudo().create({
            'name': self.signed_contract_name,
            'raw': content,
            'mimetype': 'application/pdf',
            'res_model': 'mail.message',
            'res_id': 0,
        })
        # The attachment is deleted together with the email, once it has been sent.
        template.send_mail(
            self.id,
            email_layout_xmlid='mail.mail_notification_light',
            email_values={
                'attachment_ids': attachment.ids, 'model': False, 'res_id': False, 'auto_delete': True},
        )
        self.message_post(body=self.env._("The signed contract has been emailed to the customer."))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._("The contract will be sent to %s.", self.partner_email),
            },
        }

    def _get_signed_contract_bytes(self):
        self.ensure_one()
        return self.signed_contract.content if self.signed_contract else b''

    # === DRIVERS AND SPANISH REGISTER === #

    def action_add_customer_as_driver(self):
        self.ensure_one()
        if self.partner_is_company:
            raise UserError(self.env._(
                "%s is a company. Add the person who drives.", self.partner_id.name))
        if self.person_ids.filtered(lambda person: person.role == 'main'):
            raise UserError(self.env._("This rental already has a main driver."))
        self.env['myndaris.rental.person'].create({
            'booking_id': self.id,
            'role': 'main',
            **self.env['myndaris.rental.person']._get_values_from_partner(self.partner_id),
        })

    def action_open_drivers(self):
        """Correct the data of the drivers when the contract is already signed."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.rental.person',
            'view_mode': 'list,form',
            'domain': [('booking_id', '=', self.id)],
            'context': {'create': False},
            'name': self.env._("Drivers"),
        }

    def _get_renter(self):
        """Return who rents the vehicle: a person of the contract, or nothing if it is only a contact."""
        self.ensure_one()
        renter = self.person_ids.filtered(lambda person: person.role == 'renter')
        if renter or self.partner_is_company:
            return renter[:1]
        driver = self.person_ids.filtered(lambda person: person.role == 'main')[:1]
        if driver.partner_id == self.partner_id:
            return driver

        def get_words(name):
            return set(re.findall(r'\w+', remove_accents(name or '').lower()))

        # The driver was written by hand: a name with nothing in common is another person.
        return driver if get_words(driver.name) & get_words(self.partner_id.name) else driver.browse()

    def _get_renter_name(self):
        return self._get_renter().name or self.partner_id.name

    def _get_drivers(self):
        """Return the main driver first and then the others."""
        self.ensure_one()
        drivers = self.person_ids.filtered(lambda person: person.role != 'renter')
        return drivers.sorted(lambda person: (person.role != 'main', person.id))

    def _get_register_missing(self):
        self.ensure_one()
        _ = self.env._
        missing = []
        company = self.company_id.sudo()
        partner = self.partner_id
        vehicle = self.vehicle_id

        def check(title, values):
            labels = [label for label, value in values if not value]
            if labels:
                missing.append(f"{title}: {', '.join(labels)}")

        check(_("Your company"), [
            (_("tax ID"), company.vat), (_("address"), company.street), (_("town"), company.city),
            (_("province"), company.state_id), (_("country"), company.country_id),
            (_("phone"), company.phone), (_("email"), company.email)])
        drivers = self._get_drivers()
        main_driver = drivers.filtered(lambda person: person.role == 'main')
        if not self._get_renter() and (self.partner_is_company or main_driver):
            check(_("Customer"), [
                (_("tax ID"), partner.vat), (_("address"), partner.street), (_("town"), partner.city),
                (_("country"), partner.country_id), (_("phone or email"), partner.phone or partner.email)])
        if not main_driver:
            missing.append(_("The main driver"))
        for person in self._get_renter() | drivers:
            if person.register_missing:
                missing.append(f"{person.name}: {person.register_missing}")
        check(_("Vehicle"), [
            (_("plate"), vehicle.license_plate), (_("make"), vehicle.brand_id),
            (_("model"), vehicle.model_id), (_("VIN (chassis number)"), vehicle.vin_sn),
            (_("colour"), vehicle.color)])
        check(_("Payment"), [
            (_("method"), self.payment_type),
            (_("details"), self.payment_reference or self.payment_type == 'cash'),
            (_("who pays"), self.payment_holder), (_("date"), self.payment_date)])
        if not self.signed_on:
            missing.append(_("The signature of the contract"))
        return missing

    def _add_communications(self, kind, moment):
        """Note what has to be communicated to the Spanish authority. The module sends nothing."""
        # sudo: the front desk creates them without having access to the register.
        self.env['myndaris.rental.communication'].sudo().create([
            {'booking_id': booking.id, 'kind': kind, 'event_at': moment}
            for booking in self if booking.spain_register])

    def _remove_communications(self, kind):
        self.sudo().communication_ids.filtered(
            lambda line: line.kind == kind and not line.done_at).unlink()

    # === PRIVACY === #

    @api.model
    def _cron_delete_personal_data(self):
        """Delete the data of the drivers, the signatures and the photos at the end of their period.

        For the Spanish register it is three years from the end of the service: Royal Decree 933/2021,
        article 5.3, https://www.boe.es/buscar/act.php?id=BOE-A-2021-17461
        """
        now = fields.Datetime.now()
        for company in self.env['res.company'].search([]):
            limit = now - relativedelta(years=company.myndaris_rental_retention_years)
            self.search([
                ('company_id', '=', company.id),
                ('data_deleted_on', '=', False),
                '|', '|', '|',
                '&', ('state', '=', 'returned'), ('date_in', '<', limit),
                '&', ('state', '=', 'cancelled'), ('cancelled_on', '<', limit),
                '&', ('state', 'in', ('draft', 'booked')), ('date_end', '<', limit),
                # The reopened rentals that were communicated are part of the register.
                '&', '&', ('state', '=', 'draft'), ('communication_ids', '=', False),
                ('date_end', '<', now - timedelta(days=DRAFT_DATA_DAYS)),
            ])._delete_personal_data()

    def _delete_personal_data(self):
        bookings = self.sudo()
        # super: the contract is no longer needed, so its signature does not lock anything. The date goes
        # first, because it also lets the drivers of an ended rental be deleted.
        super(RentalBooking, bookings).write({
            'signature': False, 'signed_by': False, 'signed_contract': False, 'payment_type': False,
            'payment_reference': False, 'payment_holder': False, 'payment_card_expiry': False,
            'payment_date': False, 'data_deleted_on': fields.Date.today(),
        })
        bookings._get_photos().unlink()
        bookings.person_ids.unlink()
        bookings.communication_ids.filtered(lambda line: not line.done_at).unlink()

    # === REPORTS === #

    def _get_contract_lines(self):
        """Return the texts and amounts of the price in the language of the document."""
        self.ensure_one()
        lines = [(
            self.env._("Rental, %s day(s)", self.days), self._get_price_details(), self.rental_amount)]
        for charge in self.extra_ids | self.charge_ids:
            details = ""
            if charge.quantity * charge.days != 1:
                details = f"{charge.quantity * charge.days:g} x {self._format_money(charge.price_unit)}"
            lines.append((charge._get_text(), details, charge.amount))
        return lines

    def _get_price_details(self):
        """Explain the price with the rate, or return an empty text if another one was agreed."""
        self.ensure_one()
        if not self.rate_id:
            return ""
        price, details = self.rate_id._get_price(
            self.days or 1, self._get_first_day(), self.company_id)
        return details if self.currency_id.compare_amounts(price, self.rental_amount) == 0 else ""

    def _get_date_text(self, date):
        return format_date(self.env, date) if date else ""
