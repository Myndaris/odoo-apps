import csv
import io
from datetime import datetime, time

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date


class GuestBook(models.TransientModel):
    _name = 'myndaris.guest.book'
    _description = "Register Book"

    date_from = fields.Date(
        string="From", required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(
        string="To", required=True, default=lambda self: fields.Date.context_today(self))
    property_ids = fields.Many2many(
        comodel_name='myndaris.guest.property', string="Properties",
        help="Leave it empty to include all of them.")

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for book in self:
            if book.date_to < book.date_from:
                raise ValidationError(_("The end date must be after the start date."))

    # === ACTION METHODS === #

    def action_print(self):
        self.ensure_one()
        self._check_has_travellers()
        return self.env.ref('myndaris_guest_register.action_report_guest_book').report_action(self)

    def action_export(self):
        """Download the CSV. It is made on the fly: no copy of the data stays in Odoo."""
        self.ensure_one()
        self._check_has_travellers()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/myndaris_guest_register/book/{self.id}',
            'target': 'self',
        }

    def _check_has_travellers(self):
        if not any(travellers for _property, travellers in self._get_book()):
            raise UserError(_("There are no completed check-ins between those dates."))

    # === BUSINESS METHODS === #

    def _get_book(self):
        """Return the travellers of the completed check-ins, in order of arrival, for each property.

        :rtype: list(tuple(myndaris.guest.property, myndaris.guest.traveller))
        """
        self.ensure_one()
        book = []
        properties = self.property_ids or self.env['myndaris.guest.property'].with_context(
            active_test=False).search([('company_id', 'in', self.env.companies.ids)])
        for guest_property in properties:
            start = guest_property._to_utc(datetime.combine(self.date_from, time()))
            end = guest_property._to_utc(datetime.combine(self.date_to + relativedelta(days=1), time()))
            travellers = self.env['myndaris.guest.traveller'].search([
                ('property_id', '=', guest_property.id),
                ('stay_state', '=', 'done'),
                ('checkin', '>=', start),
                ('checkin', '<', end),
            ], order='checkin, stay_id, sequence, id')
            if travellers:
                book.append((guest_property, travellers))
        return book

    def _get_period_text(self):
        self.ensure_one()
        return _(
            "Arrivals from %(start)s to %(end)s",
            start=format_date(self.env, self.date_from), end=format_date(self.env, self.date_to))

    def _get_csv(self):
        """Return the register book as a CSV file that spreadsheets open directly.

        :rtype: bytes
        """
        self.ensure_one()
        output = io.StringIO()
        writer = csv.writer(output, delimiter=';')
        writer.writerow([
            _("Holder"), _("Holder Tax ID"), _("Property"), _("Property Type"), _("Property Code"),
            _("Property Address"), _("Rooms"), _("Internet"), _("Stay"), _("Booking Reference"),
            _("Booked On"), _("Check-in"), _("Check-out"), _("Number of Travellers"), _("First Name"),
            _("First Surname"), _("Second Surname"), _("Sex"), _("Document Type"), _("Document Number"),
            _("Support Number"), _("Nationality"), _("Date of Birth"), _("Address"), _("Postal Code"),
            _("Town"), _("Country of Residence"), _("Landline"), _("Mobile"), _("Email"),
            _("Relationship"), _("Accompanying Adult"), _("Signature"), _("Payment Method"),
            _("Paid By"), _("Payment Details"), _("Card Expiry"), _("Payment Date"),
        ])
        for guest_property, travellers in self._get_book():
            holder = guest_property.partner_id
            for traveller in travellers:
                stay = traveller.stay_id
                writer.writerow([self._protect_cell(value) for value in (
                    holder.name, holder.vat, guest_property.name,
                    self._get_label(guest_property, 'property_type'), guest_property.authority_code,
                    guest_property._get_address(), guest_property.room_count,
                    _("Yes") if guest_property.has_internet else _("No"),
                    stay.name, stay.booking_reference or stay.name,
                    self._get_local_text(guest_property, stay.booked_at),
                    self._get_local_text(guest_property, stay.checkin),
                    self._get_local_text(guest_property, stay.checkout),
                    stay.traveller_count,
                    traveller.first_name, traveller.surname1, traveller.surname2,
                    self._get_label(traveller, 'sex'), self._get_label(traveller, 'document_type'),
                    traveller.document_number, traveller.support_number, traveller.nationality_id.name,
                    traveller.birth_date, traveller.street, traveller.zip, traveller.city,
                    traveller.country_id.name, traveller.phone, traveller.mobile, traveller.email,
                    self._get_label(traveller, 'relationship') if traveller.is_minor else '',
                    traveller.guardian_id.name if traveller.is_minor else '',
                    self._get_label(traveller, 'signature_state'),
                    self._get_label(stay, 'payment_type'), stay.payment_holder, stay.payment_reference,
                    stay.payment_card_expiry, stay.payment_date,
                )])
        # The mark at the beginning tells the spreadsheet that the accents are in UTF-8.
        return output.getvalue().encode('utf-8-sig')

    @api.model
    def _get_label(self, record, field):
        return dict(record._fields[field]._description_selection(self.env)).get(record[field], '')

    @api.model
    def _get_local_text(self, guest_property, moment):
        return guest_property._to_local(moment).strftime('%Y-%m-%d %H:%M')

    @api.model
    def _protect_cell(self, value):
        """Return the text of the cell so that no spreadsheet runs it as a formula."""
        text = '' if value is False or value is None else str(value)
        return f"'{text}" if text.startswith(('=', '@', '\t', '\r')) or (
            text.startswith(('+', '-')) and not text[1:].replace(' ', '').isdigit()) else text
