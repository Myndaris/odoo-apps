from odoo import api, fields, models
from odoo.exceptions import ValidationError


class RentalDamage(models.Model):
    _name = 'myndaris.rental.damage'
    _description = "Vehicle Damage"
    _order = 'repaired, date desc, id desc'

    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle', string="Vehicle", required=True, index=True, ondelete='cascade',
        compute='_compute_vehicle_id', store=True, readonly=False, precompute=True,
        domain=[('myndaris_rental_ok', '=', True)])
    booking_id = fields.Many2one(
        comodel_name='myndaris.rental.booking', string="Rental", index=True, ondelete='set null',
        readonly=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    found = fields.Selection(
        selection=[('other', "In the garage"), ('out', "On check-out"), ('in', "On return")],
        string="Found", required=True, default='other', readonly=True)
    date = fields.Date(string="Date", required=True, default=fields.Date.context_today)
    position = fields.Selection(
        selection=[
            ('front', "Front"),
            ('front_left', "Front left"),
            ('front_right', "Front right"),
            ('left', "Left side"),
            ('right', "Right side"),
            ('rear', "Rear"),
            ('rear_left', "Rear left"),
            ('rear_right', "Rear right"),
            ('roof', "Roof"),
            ('glass', "Windscreen and windows"),
            ('wheels', "Wheels and tyres"),
            ('interior', "Interior"),
            ('other', "Other"),
        ],
        string="Where", required=True, default='front')
    kind = fields.Selection(
        selection=[
            ('scratch', "Scratch"),
            ('dent', "Dent"),
            ('crack', "Crack or break"),
            ('missing', "Missing part"),
            ('stain', "Stain or tear"),
            ('other', "Other"),
        ],
        string="Damage", required=True, default='scratch')
    description = fields.Char(string="Details")
    photo = fields.Image(string="Photo", max_width=1600, max_height=1600)
    amount = fields.Monetary(
        string="Charge", help="Amount for the customer. It is added to the charges of the return.")
    repaired = fields.Boolean(string="Repaired")
    repaired_on = fields.Date(string="Repaired on", readonly=True)

    @api.depends('booking_id')
    def _compute_vehicle_id(self):
        for damage in self:
            damage.vehicle_id = damage.booking_id.vehicle_id or damage.vehicle_id

    @api.depends('position', 'kind', 'description')
    def _compute_display_name(self):
        for damage in self:
            damage.display_name = damage._get_text()

    @api.constrains('amount')
    def _check_amount(self):
        if any(damage.amount < 0 for damage in self):
            raise ValidationError(self.env._("The charge of a damage cannot be negative."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('repaired'):
                vals['repaired_on'] = fields.Date.context_today(self)
        return super().create(vals_list)

    def write(self, vals):
        if 'repaired' in vals:
            vals = {
                **vals, 'repaired_on': vals['repaired'] and fields.Date.context_today(self)}
        return super().write(vals)

    def _get_text(self):
        """Return for example "Rear left: Scratch (10 cm, on the bumper)"."""
        self.ensure_one()

        def label(name):
            return dict(self._fields[name]._description_selection(self.env)).get(self[name], "")

        text = f"{label('position')}: {label('kind')}"
        return f"{text} ({self.description})" if self.description else text
