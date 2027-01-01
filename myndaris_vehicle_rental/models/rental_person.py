import re

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

# The letter of a DNI or a NIE is the remainder of its number divided by 23.
CONTROL_LETTERS = 'TRWAGMYFPDXBNJZSQVHLCKE'
SPANISH_NUMBERS = {'dni': re.compile(r'\d{8}[A-Z]'), 'nie': re.compile(r'[XYZ]\d{7}[A-Z]')}
CODE_FIELDS = ('document_number', 'licence_number', 'licence_support')
COPIED_FIELDS = (
    'first_name', 'surname1', 'surname2', 'sex', 'birth_date', 'nationality_id', 'document_type',
    'document_number', 'street', 'zip', 'city', 'country_id', 'phone', 'mobile', 'email',
    'licence_number', 'licence_class', 'licence_date', 'licence_expiry', 'licence_support',
    'licence_country_id', 'partner_id',
)


class RentalPerson(models.Model):
    """Drivers and customers with the data of Annex II of Royal Decree 933/2021, points 2 to 4.

    Each rental keeps its own copy, because it is deleted at the end of the period of that rental.
    https://www.boe.es/buscar/act.php?id=BOE-A-2021-17461
    """

    _name = 'myndaris.rental.person'
    _description = "Rental Driver"
    _order = 'booking_id desc, id'

    booking_id = fields.Many2one(
        comodel_name='myndaris.rental.booking', string="Rental", required=True, index=True,
        ondelete='cascade')
    company_id = fields.Many2one(related='booking_id.company_id', store=True, index=True)
    vehicle_id = fields.Many2one(related='booking_id.vehicle_id', string="Vehicle")
    date_start = fields.Datetime(related='booking_id.date_start', string="Pick-up", store=True)
    partner_id = fields.Many2one(comodel_name='res.partner', string="Contact", ondelete='set null')
    role = fields.Selection(
        selection=[
            ('main', "Main driver"),
            ('additional', "Additional driver"),
            ('renter', "Customer who does not drive"),
        ],
        string="Role", required=True, default='main',
        help="If the customer is a person who does not drive, add them too: the register needs their "
             "data. If it is a company, its data comes from the contact.")
    name = fields.Char(string="Full Name", compute='_compute_name', store=True)

    first_name = fields.Char(string="First Name", required=True)
    surname1 = fields.Char(string="First Surname")
    surname2 = fields.Char(string="Second Surname")
    sex = fields.Selection(
        selection=[('female', "Female"), ('male', "Male"), ('other', "Other")], string="Sex")
    birth_date = fields.Date(string="Date of Birth")
    nationality_id = fields.Many2one(comodel_name='res.country', string="Nationality")
    document_type = fields.Selection(
        selection=[
            ('dni', "DNI (Spanish identity card)"),
            ('nie', "TIE / NIE (residence in Spain)"),
            ('passport', "Passport"),
            ('other', "Other identity card"),
        ],
        string="Document Type")
    document_number = fields.Char(string="Document Number", index='btree_not_null')
    street = fields.Char(string="Address")
    zip = fields.Char(string="Postal Code")
    city = fields.Char(string="Town")
    country_id = fields.Many2one(comodel_name='res.country', string="Country of Residence")
    phone = fields.Char(string="Landline")
    mobile = fields.Char(string="Mobile")
    email = fields.Char(string="Email")

    licence_number = fields.Char(string="Licence Number")
    licence_class = fields.Char(string="Licence Class", default="B", help="For example B, A2 or C1.")
    licence_date = fields.Date(string="Licence Issued on")
    licence_expiry = fields.Date(string="Licence Valid until")
    licence_support = fields.Char(
        string="Licence Support Number",
        help="Number of the card itself, different from the number of the licence.")
    licence_country_id = fields.Many2one(comodel_name='res.country', string="Licence Country")

    age = fields.Integer(string="Age at Pick-up", compute='_compute_licence_warning')
    licence_warning = fields.Char(string="Warning", compute='_compute_licence_warning')
    register_missing = fields.Char(string="Missing Data", compute='_compute_register_missing')

    # === COMPUTE METHODS === #

    @api.depends('first_name', 'surname1', 'surname2')
    def _compute_name(self):
        for person in self:
            person.name = " ".join(filter(None, (
                person.first_name, person.surname1, person.surname2)))

    @api.depends(
        'role', 'birth_date', 'licence_date', 'licence_expiry', 'booking_id.date_start',
        'booking_id.date_end', 'booking_id.rate_id')
    def _compute_licence_warning(self):
        """Compare the driver with the rate. The text does not repeat any data of the person."""
        _ = self.env._
        for person in self:
            booking = person.booking_id
            start = fields.Date.to_date(booking.date_start) or fields.Date.today()
            end = fields.Date.to_date(booking.date_end) or start
            person.age = relativedelta(start, person.birth_date).years if person.birth_date else 0
            warnings = []
            if person.role != 'renter':
                rate = booking.rate_id
                if person.licence_expiry and person.licence_expiry < end:
                    warnings.append(_("the driving licence expires before the return"))
                if person.birth_date and rate.min_age and person.age < rate.min_age:
                    warnings.append(_("younger than %s", rate.min_age))
                if person.licence_date and rate.min_licence_years and relativedelta(
                        start, person.licence_date).years < rate.min_licence_years:
                    warnings.append(_("licence held for less than %s year(s)", rate.min_licence_years))
            role = dict(self._fields['role']._description_selection(self.env)).get(person.role)
            person.licence_warning = f"{role}: {', '.join(warnings)}." if warnings else False

    @api.depends(
        'role', 'first_name', 'surname1', 'surname2', 'sex', 'birth_date', 'nationality_id',
        'document_type', 'document_number', 'street', 'city', 'country_id', 'phone', 'mobile', 'email',
        'licence_number', 'licence_class', 'licence_expiry', 'licence_support')
    def _compute_register_missing(self):
        for person in self:
            needed = [
                'first_name', 'surname1', 'sex', 'document_type', 'document_number', 'nationality_id',
                'birth_date', 'street', 'city', 'country_id',
            ]
            if person.document_type == 'dni':
                needed.append('surname2')
            if person.role != 'renter':
                needed += ['licence_class', 'licence_number', 'licence_expiry', 'licence_support']
            missing = [
                self._fields[name]._description_string(self.env) for name in needed if not person[name]]
            if not (person.phone or person.mobile or person.email):
                missing.append(self.env._("Mobile or Email"))
            if person._has_wrong_number():
                missing.append(self.env._("the letter of the document does not match its number"))
            person.register_missing = ", ".join(missing) or False

    # === ONCHANGE === #

    @api.onchange('document_number')
    def _onchange_document_number(self):
        """Fill in the form of someone who has rented before."""
        number = self._normalize_code(self.document_number)
        self.document_number = number
        if not number or self.surname1:
            return
        previous = self.search([
            ('document_number', '=', number), ('company_id', 'in', self.env.companies.ids),
            ('id', '!=', self._origin.id)], order='id desc', limit=1)
        if previous:
            self.update(previous._get_copied_values())

    @api.onchange('document_type')
    def _onchange_document_type(self):
        if self.document_type == 'dni' and not self.nationality_id:
            self.nationality_id = self.env.ref('base.es', raise_if_not_found=False)

    # === CONSTRAINTS === #

    @api.constrains('role', 'booking_id')
    def _check_main_driver(self):
        for booking in self.booking_id:
            if len(booking.person_ids.filtered(lambda person: person.role == 'main')) > 1:
                raise ValidationError(self.env._(
                    "The rental %s can only have one main driver. Choose \"Additional driver\" for the "
                    "others.", booking.name))

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        people = super().create([self._normalize_codes(vals) for vals in vals_list])
        people._check_contract_is_open()
        return people

    def write(self, vals):
        if {'role', 'booking_id'} & set(vals):
            self._check_contract_is_open()
        return super().write(self._normalize_codes(vals))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_signed(self):
        self._check_contract_is_open()

    def _check_contract_is_open(self):
        for booking in self.booking_id:
            if booking.data_deleted_on:
                continue
            if booking.signed_on or booking.state in ('returned', 'cancelled'):
                raise UserError(self.env._(
                    "The drivers of %s cannot change now: the contract is signed or the rental has "
                    "ended. You can still correct their data.", booking.name))

    @api.model
    def _normalize_code(self, value):
        """Write the numbers always the same way: capital letters, without spaces or marks."""
        return re.sub(r'[\s./-]', '', value).upper() if value else value

    @api.model
    def _normalize_codes(self, vals):
        return {
            name: self._normalize_code(value) if name in CODE_FIELDS else value
            for name, value in vals.items()
        }

    # === BUSINESS METHODS === #

    def _has_wrong_number(self):
        """Check the control letter of the Spanish documents."""
        self.ensure_one()
        pattern = SPANISH_NUMBERS.get(self.document_type)
        number = self._normalize_code(self.document_number)
        if not pattern or not number:
            return False
        if not pattern.fullmatch(number):
            return True
        digits = int(number[:-1].translate(str.maketrans('XYZ', '012')))
        return CONTROL_LETTERS[digits % 23] != number[-1]

    def _get_copied_values(self):
        self.ensure_one()
        return {
            name: self[name].id if self._fields[name].type == 'many2one' else self[name]
            for name in COPIED_FIELDS
        }

    @api.model
    def _get_values_from_partner(self, partner):
        """Return the data of a contact, or everything if they have rented before."""
        previous = self.search([
            ('partner_id', '=', partner.id), ('company_id', 'in', self.env.companies.ids)],
            order='id desc', limit=1)
        if previous:
            return previous._get_copied_values()
        words = (partner.name or "").split()
        return {
            'partner_id': partner.id,
            'first_name': words[0] if words else "?",
            'surname1': words[1] if len(words) > 1 else False,
            'surname2': " ".join(words[2:]) or False,
            'street': partner.street,
            'zip': partner.zip,
            'city': partner.city,
            'country_id': partner.country_id.id,
            'mobile': partner.mobile or partner.phone,
            'email': partner.email,
        }

    def _get_document_text(self):
        self.ensure_one()
        label = {
            'dni': "DNI", 'nie': "NIE", 'passport': self.env._("Passport"),
            'other': self.env._("Identity card"),
        }.get(self.document_type, "")
        return f"{label} {self.document_number or ''}".strip()

    def _get_address_text(self):
        self.ensure_one()
        town = " ".join(filter(None, (self.zip, self.city)))
        return ", ".join(filter(None, (self.street, town, self.country_id.name)))

    def _get_contact_text(self):
        self.ensure_one()
        return " · ".join(filter(None, (self.mobile, self.phone, self.email)))
