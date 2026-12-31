import re
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize

# Royal Decree 933/2021, article 4.2: everyone over fourteen signs the entry form, and the adult who
# accompanies younger children gives their data. https://www.boe.es/buscar/act.php?id=BOE-A-2021-17461
SIGNATURE_AGE = 14
ADULT_AGE = 18
# The letter of a DNI or NIE is the remainder of its number divided by 23.
CONTROL_LETTERS = 'TRWAGMYFPDXBNJZSQVHLCKE'
DNI_RE = re.compile(r'\d{8}[A-Z]')
NIE_RE = re.compile(r'[XYZ]\d{7}[A-Z]')
OTHER_DOCUMENT_RE = re.compile(r'[A-Z0-9]{4,20}')
# DNI: three letters and six digits. TIE: one letter and eight digits; the certificate of European
# Union citizens has eight digits, sometimes with a letter.
SUPPORT_RE = {
    'dni': re.compile(r'[A-Z]{3}\d{6}'),
    'tie': re.compile(r'[A-Z]?\d{8}'),
}
PHONE_RE = re.compile(r'(\+|00)?[\d\s().-]{6,25}')
CODE_FIELDS = ('document_number', 'support_number')
# Data of the entry form: a signature is only valid for the values it was given for.
SIGNED_FIELDS = (
    'first_name', 'surname1', 'surname2', 'sex', 'birth_date', 'nationality_id', 'document_type',
    'document_number', 'support_number', 'street', 'zip', 'city', 'country_id', 'phone', 'mobile', 'email',
    'relationship', 'guardian_id',
)


class GuestTraveller(models.Model):
    _name = 'myndaris.guest.traveller'
    _description = "Traveller"
    _order = 'checkin desc, stay_id desc, sequence, id'

    stay_id = fields.Many2one(
        comodel_name='myndaris.guest.stay', string="Stay", required=True, index=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Full Name", compute='_compute_name', store=True)

    # Data of the travellers (Annex I, part A, point 3)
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
            ('tie', "TIE / NIE (residence in Spain)"),
            ('passport', "Passport"),
            ('other', "Other identity card (EU)"),
            ('none', "No document (under 14 only)"),
        ],
        string="Document Type",
    )
    document_number = fields.Char(string="Document Number")
    support_number = fields.Char(
        string="Support Number",
        help="Number of the card itself, only for DNI and TIE. DNI: three letters and six digits. TIE: "
             "the letter E and eight digits.")
    street = fields.Char(string="Address")
    zip = fields.Char(string="Postal Code")
    city = fields.Char(string="Town")
    country_id = fields.Many2one(comodel_name='res.country', string="Country of Residence")
    phone = fields.Char(string="Landline")
    mobile = fields.Char(string="Mobile")
    email = fields.Char(string="Email")
    relationship = fields.Selection(
        selection=[
            ('child', "Son or daughter"),
            ('grandchild', "Grandchild"),
            ('sibling', "Brother or sister"),
            ('nephew', "Nephew or niece"),
            ('ward', "Under legal guardianship"),
            ('relative', "Other relative"),
            ('none', "Not related"),
        ],
        string="Relationship",
        help="Only for people under eighteen: what they are to the adult who accompanies them.",
    )
    guardian_id = fields.Many2one(
        comodel_name='myndaris.guest.traveller', string="Accompanying Adult",
        domain="[('stay_id', '=', stay_id), ('id', '!=', id)]", ondelete='set null',
        help="Save the stay first to be able to choose another traveller.")

    # Signature
    signature = fields.Binary(string="Signature", attachment=False, copy=False)
    signed_at = fields.Datetime(string="Signed On", readonly=True, copy=False)
    signed_on_paper = fields.Boolean(
        string="Signed on Paper", copy=False,
        help="Tick it when the traveller has signed the printed entry form. Keep that sheet.")
    signature_state = fields.Selection(
        selection=[
            ('signed', "Signed"),
            ('paper', "Signed on paper"),
            ('missing', "Missing"),
            ('not_needed', "Not needed"),
        ],
        string="Signature Status",
        compute='_compute_age',
    )
    age = fields.Integer(string="Age at Check-in", compute='_compute_age')
    is_minor = fields.Boolean(compute='_compute_age')
    pending_text = fields.Text(string="Pending", compute='_compute_pending_text')
    is_complete = fields.Boolean(string="Complete", compute='_compute_pending_text')

    # Copied from the stay for the lists of the register book
    company_id = fields.Many2one(related='stay_id.company_id', store=True, index=True)
    property_id = fields.Many2one(related='stay_id.property_id', store=True, index=True)
    checkin = fields.Datetime(related='stay_id.checkin', store=True, index=True)
    checkout = fields.Datetime(related='stay_id.checkout', store=True)
    stay_state = fields.Selection(related='stay_id.state', string="Stay Status", store=True)

    # === COMPUTE METHODS === #

    @api.depends('first_name', 'surname1', 'surname2')
    def _compute_name(self):
        for traveller in self:
            traveller.name = " ".join(filter(None, (
                traveller.first_name, traveller.surname1, traveller.surname2)))

    @api.depends('birth_date', 'stay_id.checkin', 'stay_id.property_id.tz', 'signature', 'signed_on_paper')
    def _compute_age(self):
        for traveller in self:
            age = traveller._get_age()
            traveller.age = age or 0
            traveller.is_minor = age is not None and age < ADULT_AGE
            if traveller.signature:
                traveller.signature_state = 'signed'
            elif traveller.signed_on_paper:
                traveller.signature_state = 'paper'
            elif age is not None and age < SIGNATURE_AGE:
                traveller.signature_state = 'not_needed'
            else:
                traveller.signature_state = 'missing'

    @api.depends(
        'first_name', 'surname1', 'surname2', 'sex', 'birth_date', 'nationality_id', 'document_type',
        'document_number', 'support_number', 'street', 'zip', 'city', 'country_id', 'phone', 'mobile',
        'email', 'relationship', 'guardian_id.birth_date', 'signature', 'signed_on_paper', 'stay_id.checkin',
        'stay_id.property_id.activity_type', 'stay_id.traveller_ids.document_number')
    def _compute_pending_text(self):
        for traveller in self:
            pending = traveller._get_pending()
            traveller.pending_text = "\n".join(pending) or False
            traveller.is_complete = not pending

    # === ONCHANGE === #

    @api.onchange('document_type')
    def _onchange_document_type(self):
        if self.document_type == 'dni' and not self.nationality_id:
            self.nationality_id = self.env.ref('base.es', raise_if_not_found=False)
        if self.document_type not in SUPPORT_RE:
            self.support_number = False
        if self.document_type == 'none':
            self.document_number = False

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        travellers = super().create([self._normalize_codes(vals) for vals in vals_list])
        travellers._check_register_is_open()
        return travellers

    def write(self, vals):
        self._check_register_is_open()
        vals = self._normalize_codes(vals)
        if 'signature' in vals and 'signed_at' not in vals:
            vals['signed_at'] = fields.Datetime.now() if vals['signature'] else False
        signed = self.browse()
        if 'signature' not in vals and not vals.keys().isdisjoint(SIGNED_FIELDS):
            signed = self.filtered('signature')
        before = {traveller: traveller._get_signed_data() for traveller in signed}
        result = super().write(vals)
        if 'stay_id' in vals:
            self._check_register_is_open()
        changed = signed.filtered(lambda traveller: traveller._get_signed_data() != before[traveller])
        if changed:
            changed.write({'signature': False})
            # The guest form works in sudo mode and asks for the new signature right away.
            if not self.env.su:
                for traveller in changed:
                    traveller.stay_id._message_log(body=_(
                        "Traveller %s: the signature has been removed because the data has changed.",
                        traveller._get_number()))
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_in_register(self):
        self._check_register_is_open()

    def _check_register_is_open(self):
        if any(traveller.stay_id.state == 'done' for traveller in self):
            raise UserError(_(
                "This check-in is complete and belongs to the register. Reopen it to change its data."))

    @api.model
    def _normalize_codes(self, vals):
        """Write the numbers of the documents always the same way: capital letters, without spaces."""
        return {
            field: re.sub(r'[\s./-]', '', value).upper() if field in CODE_FIELDS and value else value
            for field, value in vals.items()
        }

    # === ACTION METHODS === #

    def action_remove_signature(self):
        """Remove a signature made by mistake, so that the traveller can sign again."""
        for traveller in self.filtered('signature'):
            traveller.signature = False
            traveller.stay_id._message_log(body=_("Traveller %s: signature removed.", traveller._get_number()))

    # === BUSINESS METHODS === #

    def _get_number(self):
        """Return the position in the stay, to identify the traveller without personal data."""
        self.ensure_one()
        return self.stay_id.traveller_ids.ids.index(self.id) + 1

    def _get_signed_data(self):
        self.ensure_one()
        return [self[field] or False for field in SIGNED_FIELDS]

    def _get_age(self):
        """Return the age on the day of the check-in, or ``None`` without a date of birth."""
        self.ensure_one()
        stay = self.stay_id
        if not self.birth_date or not stay.checkin or not stay.property_id:
            return None
        return relativedelta(stay.property_id._to_local(stay.checkin).date(), self.birth_date).years

    def _needs_support_number(self):
        """The support number is asked only to professional hosts (Annex I, points A.3.f and B.3)."""
        self.ensure_one()
        return (
            self.document_type in SUPPORT_RE
            and self.stay_id.property_id.activity_type == 'professional'
        )

    def _get_problems(self, others=None):
        """Check the data that Annex I of Royal Decree 933/2021 asks for.

        :param others: the other travellers of the stay, when this one is not saved yet
        :return: the missing fields and the messages of the wrong ones by field name. The messages never
                 repeat the data of the traveller.
        :rtype: tuple(list, dict)
        """
        self.ensure_one()
        if others is None:
            others = self.stay_id.traveller_ids - self
        age = self._get_age()
        is_adult = age is None or age >= ADULT_AGE
        needed = [
            'first_name', 'surname1', 'sex', 'birth_date', 'nationality_id', 'document_type', 'street',
            'city', 'country_id',
        ]
        if self.document_type != 'none':
            needed.append('document_number')
        if self.document_type == 'dni':
            needed.append('surname2')
        if self._needs_support_number():
            needed.append('support_number')
        if self.country_id.code == 'ES':
            needed.append('zip')
        if not is_adult:
            needed.append('relationship')
            if age < SIGNATURE_AGE or self.relationship != 'none':
                needed.append('guardian_id')
        missing = [field for field in needed if not self[field]]
        wrong = {}

        if self.birth_date and not date(1900, 1, 1) <= self.birth_date <= fields.Date.today():
            wrong['birth_date'] = _("Check the date of birth.")
        if self.document_type == 'none' and age is not None and age >= SIGNATURE_AGE:
            wrong['document_type'] = _("From the age of fourteen an identity document is necessary.")
        elif self.document_type == 'dni' and self.nationality_id and self.nationality_id.code != 'ES':
            wrong['document_type'] = _(
                "Only Spanish nationals have a DNI. Choose the passport or the TIE / NIE.")
        wrong.update(self._get_document_problems())
        if self.document_number and self.document_number in others.mapped('document_number'):
            wrong.setdefault('document_number', _("Another traveller already has this number."))
        for field in ('phone', 'mobile'):
            if self[field] and not (
                PHONE_RE.fullmatch(self[field]) and sum(char.isdigit() for char in self[field]) >= 6
            ):
                wrong[field] = _("Check the phone number. For other countries, write it with its prefix.")
        if self.email and not email_normalize(self.email):
            wrong['email'] = _("Check the email address.")
        if is_adult and not (self.phone or self.mobile or self.email):
            wrong['mobile'] = _("Write at least a phone number or an email address.")
        if self.guardian_id and not is_adult:
            guardian_age = self.guardian_id._get_age()
            if self.guardian_id.id not in others.ids or guardian_age is None or guardian_age < ADULT_AGE:
                wrong['guardian_id'] = _("Choose an adult of the same stay.")
        return missing, wrong

    def _get_document_problems(self):
        self.ensure_one()
        wrong = {}
        number = self.document_number or ''
        support = self.support_number or ''
        if number and self.document_type in ('dni', 'tie'):
            if not (DNI_RE if self.document_type == 'dni' else NIE_RE).fullmatch(number):
                wrong['document_number'] = (
                    _("A DNI has eight digits and a letter.") if self.document_type == 'dni'
                    else _("A NIE has a letter (X, Y or Z), seven digits and another letter."))
            else:
                digits = int(number[:-1].translate(str.maketrans('XYZ', '012')))
                if CONTROL_LETTERS[digits % 23] != number[-1]:
                    wrong['document_number'] = _("The final letter does not match the number. Check it.")
        elif number and self.document_type != 'none' and not OTHER_DOCUMENT_RE.fullmatch(number):
            wrong['document_number'] = _("Write only the letters and digits of the document number.")
        if support and self._needs_support_number() and not SUPPORT_RE[self.document_type].fullmatch(support):
            wrong['support_number'] = (
                _("The support number of a DNI has three letters and six digits.")
                if self.document_type == 'dni'
                else _("The support number of a TIE has the letter E and eight digits."))
        return wrong

    def _get_pending(self, number=None):
        """Return what is missing to complete the check-in of this traveller, one sentence each.

        :param int number: position of the traveller in the stay, to start each sentence with it
        """
        self.ensure_one()
        missing, wrong = self._get_problems()
        pending = []
        if missing:
            labels = [self._fields[field]._description_string(self.env) for field in missing]
            pending.append(_("Missing: %s.", ", ".join(labels)))
        pending += wrong.values()
        if self.signature_state == 'missing':
            pending.append(_("The signature is missing."))
        if number:
            return [_("Traveller %(number)s: %(text)s", number=number, text=text) for text in pending]
        return pending

    def _get_document_text(self):
        """Return the type and the numbers of the document, for the printed register."""
        self.ensure_one()
        if self.document_type == 'none':
            return _("No document")
        label = {'dni': "DNI", 'tie': "NIE", 'passport': _("Passport"), 'other': _("Identity card")}.get(
            self.document_type, "")
        return f"{label} {self.document_number or ''}".strip()

    def _get_address_text(self):
        self.ensure_one()
        town = " ".join(filter(None, (self.zip, self.city)))
        return ", ".join(filter(None, (self.street, town, self.country_id.name)))

    def _get_contact_text(self):
        self.ensure_one()
        return " · ".join(filter(None, (self.mobile, self.phone, self.email)))

    def _get_relationship_text(self):
        """Return for example "Son or daughter of Ana López", only for minors."""
        self.ensure_one()
        if not self.is_minor or not self.relationship:
            return ""
        label = dict(self._fields['relationship']._description_selection(self.env))[self.relationship]
        if self.guardian_id:
            return _("%(relationship)s - %(adult)s", relationship=label, adult=self.guardian_id.name)
        return label
