from odoo import api, fields, models
from odoo.exceptions import UserError

PRODUCTS = {
    'extra': 'myndaris_vehicle_rental.product_extra',
    'km': 'myndaris_vehicle_rental.product_km',
    'fuel': 'myndaris_vehicle_rental.product_fuel',
    'late': 'myndaris_vehicle_rental.product_late',
    'damage': 'myndaris_vehicle_rental.product_damage',
    'extension': 'myndaris_vehicle_rental.product_rental',
    'other': 'myndaris_vehicle_rental.product_extra',
}
LOCKED_FIELDS = {'booking_id', 'kind', 'extra_id', 'name', 'quantity', 'price_unit'}


class RentalCharge(models.Model):
    _name = 'myndaris.rental.charge'
    _description = "Rental Charge"
    _order = 'booking_id, id'

    booking_id = fields.Many2one(
        comodel_name='myndaris.rental.booking', string="Rental", required=True, index=True,
        ondelete='cascade')
    company_id = fields.Many2one(related='booking_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='booking_id.currency_id')
    kind = fields.Selection(
        selection=[
            ('extra', "Extra"),
            ('km', "Extra kilometres"),
            ('fuel', "Fuel"),
            ('late', "Delay"),
            ('damage', "Damage"),
            ('extension', "Extension"),
            ('other', "Other"),
        ],
        string="Type", required=True, default='other')
    automatic = fields.Boolean(
        string="Calculated", readonly=True, copy=False,
        help="Calculated on the return or on an extension, and not written by hand.")
    extra_id = fields.Many2one(
        comodel_name='myndaris.rental.extra', string="Extra", ondelete='restrict')
    extended_id = fields.Many2one(
        comodel_name='myndaris.rental.charge', string="Extended Extra", ondelete='cascade',
        readonly=True, copy=False, index='btree_not_null')
    damage_id = fields.Many2one(
        comodel_name='myndaris.rental.damage', string="Damage", ondelete='set null', readonly=True)
    name = fields.Char(
        string="Description", required=True, compute='_compute_name', store=True, readonly=False,
        precompute=True, copy=True)
    quantity = fields.Float(string="Quantity", default=1.0, digits=(16, 2))
    days = fields.Integer(
        string="Days", compute='_compute_days', store=True, precompute=True, aggregator=None,
        help="Days that are charged. It is 1 for the prices per rental.")
    price_unit = fields.Monetary(
        string="Price", compute='_compute_price_unit', store=True, readonly=False, precompute=True)
    amount = fields.Monetary(string="Amount", compute='_compute_amount', store=True)
    product_id = fields.Many2one(
        comodel_name='product.product', string="Product for the Invoice", ondelete='restrict',
        compute='_compute_product_id', store=True, readonly=False, precompute=True)
    invoice_id = fields.Many2one(
        comodel_name='account.move', string="Invoice", readonly=True, copy=False, index=True,
        ondelete='set null')
    is_invoiced = fields.Boolean(
        string="Invoiced", compute='_compute_is_invoiced', compute_sudo=True)

    @api.depends('extra_id')
    def _compute_name(self):
        for charge in self:
            charge.name = charge.extra_id.name or charge.name

    @api.depends('extra_id')
    def _compute_price_unit(self):
        for charge in self:
            charge.price_unit = charge.extra_id.price if charge.extra_id else charge.price_unit

    @api.depends('extra_id', 'booking_id.days')
    def _compute_days(self):
        for charge in self:
            if charge.booking_id._is_price_frozen() and charge.days:
                charge.days = charge.days
            elif charge.extra_id:
                charge.days = charge.extra_id._get_charged_days(charge.booking_id.days or 1)
            else:
                charge.days = 1

    @api.depends('quantity', 'days', 'price_unit')
    def _compute_amount(self):
        for charge in self:
            charge.amount = charge.currency_id.round(
                charge.quantity * charge.days * charge.price_unit
            ) if charge.currency_id else charge.quantity * charge.days * charge.price_unit

    @api.depends('kind', 'extra_id')
    def _compute_product_id(self):
        for charge in self:
            charge.product_id = charge.extra_id.product_id or self.env.ref(
                PRODUCTS[charge.kind or 'other'], raise_if_not_found=False)

    @api.depends('invoice_id.state', 'invoice_id.payment_state')
    def _compute_is_invoiced(self):
        for charge in self:
            charge.is_invoiced = charge.invoice_id._is_active_myndaris_rental_invoice()

    @api.model_create_multi
    def create(self, vals_list):
        charges = super().create(vals_list)
        charges._check_not_signed()
        return charges

    def write(self, vals):
        if not LOCKED_FIELDS & set(vals):
            return super().write(vals)
        self._check_not_invoiced()
        self._check_not_signed()
        res = super().write(vals)
        self._check_not_signed()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_fixed(self):
        self._check_not_invoiced()
        self._check_not_signed()

    def _check_not_signed(self):
        """The extras are on the contract that the customer signs. The later charges are not."""
        self.filtered(lambda charge: charge.kind == 'extra').booking_id._check_not_signed()

    def _check_not_invoiced(self):
        if any(charge.is_invoiced for charge in self):
            raise UserError(self.env._(
                "This charge is already on an invoice. Cancel or credit that invoice first."))

    def _get_text(self):
        """Return the description. The name of an extra is in the language of the document."""
        self.ensure_one()
        extra = self.extra_id
        names = extra._fields['name']._get_stored_translations(extra) if extra else None
        return extra.name if names and self.name in names.values() else self.name
