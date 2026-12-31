import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.osv import expression
from odoo.tools.misc import hmac

# The letters I, O and Q are never used in a vehicle identification number (ISO 3779). It has 17
# characters, but the ones of old vehicles are shorter.
VIN_RE = re.compile(r'[A-HJ-NPR-Z0-9]{5,17}')

# Date to remind, date of the last reminder sent and email template
REMINDERS = (
    ('next_inspection_date', 'inspection_reminded_date', 'myndaris_workshop.mail_template_inspection_reminder'),
    ('next_service_date', 'service_reminded_date', 'myndaris_workshop.mail_template_service_reminder'),
)


def normalize_plate(plate):
    """Keep only letters and digits, so that "1234-abc" and "1234 ABC" are the same plate."""
    return re.sub(r'[\W_]+', '', plate or '').upper()


class WorkshopVehicle(models.Model):
    _name = 'myndaris.workshop.vehicle'
    _description = "Workshop Vehicle"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'license_plate'
    _rec_name = 'license_plate'
    _rec_names_search = ['license_plate', 'vin', 'partner_id.name']
    _check_company_auto = True

    license_plate = fields.Char(string="License Plate", required=True, tracking=True)
    plate_key = fields.Char(
        string="Plate without Separators", compute='_compute_plate_key', store=True, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    partner_id = fields.Many2one(
        comodel_name='res.partner', string="Owner", index=True, tracking=True,
        check_company=True, ondelete='restrict')
    partner_email = fields.Char(string="Owner Email", related='partner_id.email')

    vehicle_type = fields.Selection(
        selection=[
            ('car', "Car"),
            ('motorbike', "Motorbike"),
            ('van', "Van"),
            ('industrial', "Truck or Industrial Vehicle"),
            ('other', "Other"),
        ],
        string="Type", required=True, default='car')
    make_id = fields.Many2one(
        comodel_name='myndaris.workshop.make', string="Make", ondelete='restrict')
    model_name = fields.Char(string="Model")
    description = fields.Char(string="Vehicle", compute='_compute_description')
    vin = fields.Char(
        string="VIN", tracking=True, copy=False,
        help="Vehicle identification number (chassis number): up to 17 letters and digits.")
    fuel_type = fields.Selection(
        selection=[
            ('petrol', "Petrol"),
            ('diesel', "Diesel"),
            ('hybrid', "Hybrid"),
            ('plugin_hybrid', "Plug-in Hybrid"),
            ('electric', "Electric"),
            ('gas', "LPG or CNG"),
            ('other', "Other"),
        ],
        string="Fuel")
    paint_color = fields.Char(string="Colour")
    registration_date = fields.Date(string="First Registration")
    notes = fields.Text(string="Notes")

    odometer = fields.Integer(
        string="Last Odometer Reading", tracking=True, aggregator=None,
        help="It is updated with the readings of the job orders.")
    odometer_unit = fields.Selection(related='company_id.myndaris_workshop_odometer_unit')

    next_inspection_date = fields.Date(
        string="Next Official Inspection", tracking=True,
        help="Date of the next periodic technical inspection (ITV in Spain, MOT in the United Kingdom...).")
    next_service_date = fields.Date(string="Next Service", tracking=True)
    next_service_odometer = fields.Integer(string="Next Service at", aggregator=None)
    reminder_consent = fields.Boolean(
        string="Accepts Reminders by Email", compute='_compute_reminder_consent', store=True,
        readonly=False, tracking=True, copy=False,
        help="Tick it only if the customer has said yes. It is unticked when the owner changes.")
    reminder_consent_date = fields.Datetime(
        string="Accepted on", compute='_compute_reminder_consent_date', store=True, copy=False)
    inspection_reminded_date = fields.Date(copy=False)
    service_reminded_date = fields.Date(copy=False)

    order_ids = fields.One2many(
        comodel_name='myndaris.workshop.order', inverse_name='vehicle_id', string="Job Orders")
    order_count = fields.Integer(string="Job Order Count", compute='_compute_order_count')

    def init(self):
        # Also refuses the same plate created by two users at the same time.
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS myndaris_workshop_vehicle_plate_unique
            ON myndaris_workshop_vehicle (company_id, plate_key) WHERE active
        """)

    # === COMPUTE METHODS === #

    @api.depends('license_plate')
    def _compute_plate_key(self):
        for vehicle in self:
            vehicle.plate_key = normalize_plate(vehicle.license_plate)

    @api.depends('make_id', 'model_name')
    def _compute_description(self):
        for vehicle in self:
            vehicle.description = " ".join(filter(None, [vehicle.make_id.name, vehicle.model_name]))

    @api.depends('license_plate', 'description')
    def _compute_display_name(self):
        for vehicle in self:
            vehicle.display_name = " · ".join(
                filter(None, [vehicle.license_plate, vehicle.description]))

    @api.depends('partner_id')
    def _compute_reminder_consent(self):
        # The consent belongs to a person: the next owner has to give it again.
        self.reminder_consent = False

    @api.depends('reminder_consent')
    def _compute_reminder_consent_date(self):
        now = fields.Datetime.now()
        for vehicle in self:
            vehicle.reminder_consent_date = vehicle.reminder_consent and (
                vehicle.reminder_consent_date or now)

    @api.depends('order_ids')
    def _compute_order_count(self):
        counts = dict(self.env['myndaris.workshop.order']._read_group(
            [('vehicle_id', 'in', self.ids)], ['vehicle_id'], ['__count']))
        for vehicle in self:
            vehicle.order_count = counts.get(vehicle._origin, 0)

    @api.model
    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        key = isinstance(value, str) and normalize_plate(value)
        if key and operator in ('=', 'like', 'ilike', '=like', '=ilike'):
            domain = expression.OR([
                domain, [('plate_key', '=' if operator == '=' else 'ilike', key)]])
        return domain

    # === CONSTRAINTS === #

    @api.constrains('license_plate')
    def _check_license_plate(self):
        if not all(vehicle.plate_key for vehicle in self):
            raise ValidationError(self.env._("The license plate needs at least one letter or digit."))

    @api.constrains('vin')
    def _check_vin(self):
        for vehicle in self:
            if vehicle.vin and not VIN_RE.fullmatch(vehicle.vin):
                raise ValidationError(self.env._(
                    "Check the VIN %s: it has up to 17 letters and digits, and never the letters I, O "
                    "or Q (they are the digits 1 and 0).", vehicle.vin))

    @api.constrains('odometer', 'next_service_odometer')
    def _check_odometer(self):
        if any(vehicle.odometer < 0 or vehicle.next_service_odometer < 0 for vehicle in self):
            raise ValidationError(self.env._("The odometer reading cannot be negative."))

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._clean_identifiers(vals) for vals in vals_list]
        for vals in vals_list:
            if vals.get('active', True):
                self._check_plate_is_free(
                    vals.get('license_plate'), vals.get('company_id') or self.env.company.id)
        return super().create(vals_list)

    def write(self, vals):
        vals = self._clean_identifiers(vals)
        if 'license_plate' in vals or 'company_id' in vals or 'active' in vals:
            for vehicle in self:
                if vals.get('active', vehicle.active):
                    vehicle._check_plate_is_free(
                        vals.get('license_plate', vehicle.license_plate),
                        vals.get('company_id', vehicle.company_id.id))
        return super().write(vals)

    def _check_plate_is_free(self, plate, company_id):
        """Explain what to do before the database refuses the vehicle."""
        if self.search_count([
            ('plate_key', '=', normalize_plate(plate)),
            ('company_id', '=', company_id),
            ('active', '=', True),
            ('id', 'not in', self.ids),
        ], limit=1):
            raise ValidationError(self.env._(
                "There is already a vehicle with the license plate %s. Look for it and change its "
                "owner if it has been sold: this way you keep its history.", plate))

    @api.model
    def _clean_identifiers(self, vals):
        vals = dict(vals)
        if vals.get('license_plate'):
            vals['license_plate'] = " ".join(vals['license_plate'].upper().split())
        if vals.get('vin'):
            vals['vin'] = normalize_plate(vals['vin'])
        return vals

    # === ACTION METHODS === #

    def action_view_orders(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_workshop.workshop_order_action_history')
        action['domain'] = [('vehicle_id', '=', self.id)]
        action['context'] = {'default_vehicle_id': self.id}
        return action

    def action_new_order(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("New Job Order"),
            'res_model': 'myndaris.workshop.order',
            'view_mode': 'form',
            'context': {'default_vehicle_id': self.id},
        }

    # === REMINDERS === #

    def _get_reminder_token(self):
        """Secret of the link to stop the reminders. It stops working if the owner changes."""
        self.ensure_one()
        return hmac(
            self.env(su=True), 'myndaris_workshop-reminders', (self.id, self.partner_id.id))

    def _get_reminder_url(self):
        self.ensure_one()
        return f"{self.get_base_url()}/workshop/reminders/{self.id}/{self._get_reminder_token()}"

    @api.model
    def _cron_send_reminders(self):
        """Email the owners who have accepted it when an inspection or a service is near, once for
        each date."""
        today = fields.Date.today()
        for company in self.env['res.company'].search([('myndaris_workshop_reminders', '=', True)]):
            last_day = today + timedelta(days=company.myndaris_workshop_reminder_days)
            for date_field, sent_field, template_xmlid in REMINDERS:
                template = self.env.ref(template_xmlid, raise_if_not_found=False)
                if not template:
                    continue
                vehicles = self.search([
                    ('company_id', '=', company.id),
                    ('reminder_consent', '=', True),
                    ('partner_id.email', '!=', False),
                    (date_field, '>=', today),
                    (date_field, '<=', last_day),
                ])
                for vehicle in vehicles.filtered(lambda v: v[sent_field] != v[date_field]):
                    template.send_mail(
                        vehicle.id, email_layout_xmlid='mail.mail_notification_light')
                    vehicle[sent_field] = vehicle[date_field]
                    vehicle._message_log(body=self.env._(
                        "Reminder sent to %(email)s: %(template)s",
                        email=vehicle.partner_id.email, template=template.name))
