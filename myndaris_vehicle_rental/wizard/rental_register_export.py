import csv
import io
from datetime import datetime, time, timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class RentalRegisterExport(models.TransientModel):
    _name = 'myndaris.rental.register.export'
    _description = "Export of the Spanish Rental Register"

    date_from = fields.Date(
        string="From", required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(
        string="To", required=True, default=lambda self: fields.Date.context_today(self))
    booking_ids = fields.Many2many(
        comodel_name='myndaris.rental.booking', string="Selected Rentals")
    company_ids = fields.Many2many(
        comodel_name='res.company', string="Companies", required=True, readonly=True,
        default=lambda self: self.env.companies)

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for export in self:
            if export.date_to < export.date_from:
                raise ValidationError(self.env._("The end date must be after the start date."))

    def action_export(self):
        """Download the file. It is made on the fly: no copy of the data stays in Odoo."""
        self.ensure_one()
        if not self._get_bookings():
            raise UserError(self.env._("There are no confirmed rentals with a pick-up on those dates."))
        return {
            'type': 'ir.actions.act_url',
            'url': f'/myndaris_vehicle_rental/register/{self.id}',
            'target': 'download',
        }

    def _get_bookings(self):
        self.ensure_one()
        if self.booking_ids:
            return self.booking_ids.sorted('date_start')
        Booking = self.env['myndaris.rental.booking']
        start = Booking._to_utc(datetime.combine(self.date_from, time()))
        end = Booking._to_utc(datetime.combine(self.date_to + timedelta(days=1), time()))
        return Booking.search([
            ('company_id', 'in', self.company_ids.ids),
            ('state', '!=', 'draft'),
            ('date_start', '>=', start),
            ('date_start', '<', end),
        ], order='date_start, id')

    def _get_csv(self):
        """Return a file with the data of Annex II of Royal Decree 933/2021: one row for each person.

        https://www.boe.es/buscar/act.php?id=BOE-A-2021-17461

        :rtype: bytes
        """
        self.ensure_one()
        output = io.StringIO()
        writer = csv.writer(output, delimiter=';')
        writer.writerow(self._get_header())
        for booking in self._get_bookings():
            people = [(self.env._("Customer"), booking._get_renter())]
            for number, driver in enumerate(booking._get_drivers()):
                people.append((
                    self.env._("Main driver") if not number
                    else self.env._("Additional driver %s", number), driver))
            for role, person in people:
                writer.writerow([self._protect_cell(value) for value in (
                    *self._get_contract_cells(booking), role,
                    *self._get_person_cells(booking, person))])
        # The mark at the beginning tells the spreadsheet that the accents are in UTF-8.
        return output.getvalue().encode('utf-8-sig')

    def _get_header(self):
        _ = self.env._
        return [
            _("Lessor Tax ID"), _("Lessor"), _("Lessor Town"), _("Lessor Province"), _("Lessor Country"),
            _("Lessor Address"), _("Lessor Phone"), _("Lessor Website"), _("Lessor Email"),
            _("Contract Number"), _("Status"), _("Booked on"), _("Signed on"), _("Contract Place"),
            _("Signature"), _("Pick-up Place"), _("Pick-up"), _("Return Place"), _("Return Country"),
            _("Return"), _("Make"), _("Model"), _("License Plate"), _("Chassis Number"), _("Colour"),
            _("Vehicle Type"), _("Odometer on Check-out"), _("Odometer on Return"), _("GPS Device"),
            _("Payment Method"), _("Payment Details"), _("Paid by"), _("Card Expiry"), _("Payment Date"),
            _("Role"), _("First Name or Company"), _("First Surname"), _("Second Surname"), _("Sex"),
            _("Document Number"), _("Document Type"), _("Nationality"), _("Date of Birth"), _("Address"),
            _("Postal Code"), _("Town"), _("Country of Residence"), _("Landline"), _("Mobile"),
            _("Email"), _("Licence Class"), _("Licence Valid until"), _("Licence Number"),
            _("Licence Support Number"),
        ]

    def _get_contract_cells(self, booking):
        company = booking.company_id.sudo()
        vehicle = booking.vehicle_id

        def local(moment):
            return booking._to_local(moment).strftime('%Y-%m-%d %H:%M') if moment else ''

        if booking.signed_on_paper:
            signature = self.env._("On paper")
        else:
            signature = self.env._("Yes") if booking.signed_on else self.env._("No")
        return (
            company.vat, company.name, company.city, company.state_id.name, company.country_id.name,
            ", ".join(filter(None, (company.street, company.zip, company.city))), company.phone,
            company.website, company.email,
            booking.name, self._get_label(booking, 'state'),
            local(booking.communication_ids.filtered(
                lambda line: line.kind == 'booking')[:1].event_at or booking.create_date),
            local(booking.signed_on), booking.pickup_location_id.city or company.city, signature,
            booking.pickup_location_id._get_address_text(company), local(booking.date_out or booking.date_start),
            booking.return_location_id._get_address_text(company),
            (booking.return_location_id.country_id or company.country_id).name,
            local(booking.date_in or booking.date_end),
            vehicle.brand_id.name, vehicle.model_id.name, vehicle.license_plate, vehicle.vin_sn,
            vehicle.color, self._get_label(vehicle, 'myndaris_rental_type'), booking.odometer_out or '',
            booking.odometer_in or '', vehicle.myndaris_rental_gps,
            self._get_label(booking, 'payment_type'), booking.payment_reference, booking.payment_holder,
            booking.payment_card_expiry, booking.payment_date,
        )

    def _get_person_cells(self, booking, person):
        if not person:
            partner = booking.partner_id
            return (
                partner.name, '', '', '', partner.vat, self.env._("Tax ID") if partner.vat else '',
                partner.country_id.name, '', ", ".join(filter(None, (partner.street, partner.street2))),
                partner.zip, partner.city, partner.country_id.name, partner.phone, '', partner.email,
                '', '', '', '')
        licence = (
            person.licence_class, person.licence_expiry, person.licence_number, person.licence_support,
        ) if person.role != 'renter' else ('', '', '', '')
        return (
            person.first_name, person.surname1, person.surname2, self._get_label(person, 'sex'),
            person.document_number, self._get_label(person, 'document_type'), person.nationality_id.name,
            person.birth_date, person.street, person.zip, person.city, person.country_id.name,
            person.phone, person.mobile, person.email, *licence)

    @api.model
    def _get_label(self, record, name):
        return dict(record._fields[name]._description_selection(self.env)).get(record[name], '')

    @api.model
    def _protect_cell(self, value):
        """Return the text of the cell so that no spreadsheet runs it as a formula."""
        text = '' if value is False or value is None else str(value)
        is_phone = text.startswith('+') and text[1:].replace(' ', '').isdigit()
        return f"'{text}" if text.startswith(('=', '@', '+', '-', '\t', '\r')) and not is_phone else text
