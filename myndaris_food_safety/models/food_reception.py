from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import formatLang

from .food_equipment import LIMIT_TYPES, get_limit_text, is_within_limits
from .food_record_mixin import parse_number


class FoodReception(models.Model):
    """Goods received: supplier and batch (one step back in the chain, as in article 18 of Regulation
    (EC) No 178/2002, https://eur-lex.europa.eu/eli/reg/2002/178/oj) and the checks on arrival."""
    _name = 'myndaris.food.reception'
    _description = "Food Safety Goods Reception"
    _inherit = ['myndaris.food.record.mixin']
    _order = 'date desc, id desc'
    _rec_name = 'product_name'

    _food_correctable = (
        'date', 'staff_id', 'is_void', 'note', 'product_name', 'supplier_id', 'supplier_name', 'delivery_note',
        'quantity', 'lot', 'expiry_date', 'temperature', 'packaging', 'labelling', 'decision', 'corrective_action', 'photo')
    _food_automatic = (
        'user_id', 'done_by', 'company_id', 'has_temperature', 'unit', 'limit_type', 'limit_min', 'limit_max',
        'is_temperature_wrong', 'is_expired', 'has_problem')

    product_name = fields.Char("Goods", required=True)
    goods_type_id = fields.Many2one(
        'myndaris.food.goods.type', "Type of goods", required=True, ondelete='restrict',
        help="It decides the temperature limit.")
    supplier_id = fields.Many2one(
        'res.partner', "Supplier", ondelete='restrict', index='btree_not_null',
        help="Choose it if it is one of your contacts. If not, write its name below.")
    # Always filled in: the kitchen staff cannot create contacts, and renaming one must not change the record
    supplier_name = fields.Char(
        "Name of the supplier", compute='_compute_supplier_name', store=True, readonly=False, precompute=True,
        required=True)
    delivery_note = fields.Char("Delivery note")
    quantity = fields.Char("Quantity")
    lot = fields.Char("Batch")
    expiry_date = fields.Date("Use-by or best-before date")
    has_temperature = fields.Boolean(compute='_compute_from_goods_type', store=True, precompute=True)
    unit = fields.Selection([('c', "°C"), ('f', "°F")], "Unit", compute='_compute_from_goods_type', store=True, precompute=True)
    limit_type = fields.Selection(LIMIT_TYPES, "Limit", compute='_compute_from_goods_type', store=True, precompute=True)
    limit_min = fields.Float("Lowest value", digits=(6, 1), compute='_compute_from_goods_type', store=True, precompute=True)
    limit_max = fields.Float("Highest value", digits=(6, 1), compute='_compute_from_goods_type', store=True, precompute=True)
    limit_text = fields.Char("Limits", compute='_compute_limit_text')
    temperature = fields.Float("Temperature", digits=(6, 1), aggregator=None)
    temperature_text = fields.Char("Measured temperature", store=False)
    packaging = fields.Selection([('ok', "Right"), ('bad', "Wrong")], "Packaging", required=True)
    labelling = fields.Selection([('ok', "Right"), ('bad', "Wrong")], "Labelling", required=True)
    is_temperature_wrong = fields.Boolean(
        "Temperature out of range", compute='_compute_problems', store=True, precompute=True)
    is_expired = fields.Boolean("Date already passed", compute='_compute_problems', store=True, precompute=True)
    has_problem = fields.Boolean("With a problem", compute='_compute_problems', store=True, precompute=True)
    decision = fields.Selection(
        [('accepted', "Accepted"), ('rejected', "Rejected")], "Decision", required=True, default='accepted')
    corrective_action = fields.Text(
        "Corrective action", help="What you did about the problem, or why you rejected the goods.")
    photo = fields.Image("Photo", max_width=1600, max_height=1600, help="For example, the label or the delivery note.")
    incident_ids = fields.One2many('myndaris.food.incident', 'reception_id', "Incidents")

    @api.depends('supplier_id')
    def _compute_supplier_name(self):
        for reception in self:
            reception.supplier_name = reception.supplier_id.display_name or reception.supplier_name

    @api.depends('goods_type_id')
    def _compute_from_goods_type(self):
        for reception in self:
            goods = reception.goods_type_id
            reception.has_temperature = goods.has_temperature
            reception.unit = goods.unit
            reception.limit_type = goods.limit_type
            reception.limit_min = goods.limit_min
            reception.limit_max = goods.limit_max

    @api.depends('has_temperature', 'unit', 'limit_type', 'limit_min', 'limit_max')
    @api.depends_context('lang')
    def _compute_limit_text(self):
        for reception in self:
            reception.limit_text = reception.has_temperature and get_limit_text(
                self.env, reception.unit, reception.limit_type, reception.limit_min, reception.limit_max)

    @api.depends('site_id', 'date', 'expiry_date', 'temperature', 'has_temperature', 'limit_type', 'limit_min',
                 'limit_max', 'packaging', 'labelling', 'decision')
    def _compute_problems(self):
        for reception in self:
            reception.is_temperature_wrong = reception.has_temperature and not is_within_limits(
                reception.temperature, reception.limit_type, reception.limit_min, reception.limit_max)
            reception.is_expired = bool(
                reception.expiry_date and reception.date
                and reception.expiry_date < reception.site_id._to_local(reception.date).date())
            reception.has_problem = (
                reception.is_temperature_wrong or reception.is_expired
                or reception.packaging == 'bad' or reception.labelling == 'bad'
                or reception.decision == 'rejected')

    def _get_temperature_text(self):
        self.ensure_one()
        if not self.has_temperature:
            return ''
        return f"{formatLang(self.env, self.temperature, digits=1)} {'°F' if self.unit == 'f' else '°C'}"

    def _get_problem_text(self):
        self.ensure_one()
        problems = []
        if self.is_temperature_wrong:
            problems.append(self.env._(
                "%(value)s, out of range (%(limits)s)", value=self._get_temperature_text(), limits=self.limit_text))
        if self.is_expired:
            problems.append(self.env._("date already passed"))
        if self.packaging == 'bad':
            problems.append(self.env._("wrong packaging"))
        if self.labelling == 'bad':
            problems.append(self.env._("wrong labelling"))
        if not problems and self.decision == 'rejected':
            problems.append(self.env._("goods rejected"))
        return ", ".join(problems)

    @api.onchange('temperature_text')
    def _onchange_temperature_text(self):
        if self.temperature_text:
            try:
                self.temperature = parse_number(self.env, self.temperature_text)
            except ValidationError as error:
                return {'warning': {'title': self.env._("Check the value"), 'message': error.args[0]}}

    @api.constrains(
        'corrective_action', 'expiry_date', 'temperature', 'packaging', 'labelling', 'decision', 'is_void', 'date')
    def _check_corrective_action(self):
        for reception in self:
            if reception.has_problem and not reception.is_void and not (reception.corrective_action or '').strip():
                raise ValidationError(self.env._(
                    "There is a problem with %(goods)s: %(problem)s. Write the corrective action: what you "
                    "did about it, or why you rejected the goods.",
                    goods=reception.product_name, problem=reception._get_problem_text()))

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [
            self._food_read_typed(vals, 'temperature', 'temperature_text', is_new=True) for vals in vals_list]
        for vals in vals_list:
            goods = self.env['myndaris.food.goods.type'].browse(vals.get('goods_type_id'))
            if goods.has_temperature and vals.get('temperature') is None:
                raise ValidationError(self.env._(
                    "%s: write the temperature that you have measured on arrival. If it is zero, write 0.", goods.name))
        receptions = super().create(vals_list)
        receptions._open_incidents()
        return receptions

    def write(self, vals):
        if 'photo' in vals and any(reception.photo for reception in self):
            raise UserError(self.env._("The photo of a saved record cannot be replaced or removed."))
        result = super().write(self._food_read_typed(vals, 'temperature', 'temperature_text'))
        self._open_incidents()
        return result

    def _food_text(self, name):
        if name == 'photo':
            return self.env._("Yes") if self.photo else self.env._("No")
        return super()._food_text(name)

    def _open_incidents(self):
        for reception in self:
            if reception.has_problem and not reception.is_void and not reception.incident_ids:
                reception._food_create_incident(
                    self.env._("Goods reception, %(goods)s: %(problem)s",
                               goods=reception.product_name, problem=reception._get_problem_text()),
                    'reception_id')
