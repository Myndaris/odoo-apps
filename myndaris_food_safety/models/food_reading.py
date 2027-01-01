from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import formatLang

from .food_equipment import LIMIT_TYPES, UNITS, get_limit_text, is_within_limits
from .food_record_mixin import parse_number


class FoodReading(models.Model):
    _name = 'myndaris.food.reading'
    _description = "Food Safety Temperature"
    _inherit = ['myndaris.food.record.mixin']
    _order = 'date desc, id desc'

    _food_correctable = ('date', 'staff_id', 'is_void', 'note', 'value', 'corrective_action')
    _food_automatic = (
        'user_id', 'done_by', 'company_id', 'site_id', 'unit', 'limit_type', 'limit_min', 'limit_max', 'is_out_of_range')

    equipment_id = fields.Many2one(
        'myndaris.food.equipment', "Equipment", required=True, index=True, ondelete='restrict')
    equipment_type = fields.Selection(related='equipment_id.equipment_type')
    value = fields.Float("Value", digits=(6, 1), required=True, aggregator='max')
    value_text = fields.Char("Measured value", store=False)
    # The premises and the limits are copied from the equipment when the record is created: changing
    # the plan later must not change what was right or wrong on that day.
    site_id = fields.Many2one(compute='_compute_from_equipment', store=True, precompute=True, default=None)
    unit = fields.Selection(UNITS, "Unit", compute='_compute_from_equipment', store=True, precompute=True)
    limit_type = fields.Selection(LIMIT_TYPES, "Limit", compute='_compute_from_equipment', store=True, precompute=True)
    limit_min = fields.Float(
        "Lowest value", digits=(6, 1), compute='_compute_from_equipment', store=True, precompute=True, aggregator='avg')
    limit_max = fields.Float(
        "Highest value", digits=(6, 1), compute='_compute_from_equipment', store=True, precompute=True, aggregator='avg')
    limit_text = fields.Char("Limits", compute='_compute_limit_text')
    is_out_of_range = fields.Boolean("Out of range", compute='_compute_is_out_of_range', store=True, precompute=True)
    corrective_action = fields.Text(
        "Corrective action", help="What you did about the value out of range: with the food and with the equipment.")
    incident_ids = fields.One2many('myndaris.food.incident', 'reading_id', "Incidents")

    @api.depends('equipment_id')
    def _compute_from_equipment(self):
        for reading in self:
            equipment = reading.equipment_id
            reading.site_id = equipment.site_id
            reading.unit = equipment.unit
            reading.limit_type = equipment.limit_type
            reading.limit_min = equipment.limit_min
            reading.limit_max = equipment.limit_max

    @api.depends('unit', 'limit_type', 'limit_min', 'limit_max')
    @api.depends_context('lang')
    def _compute_limit_text(self):
        for reading in self:
            reading.limit_text = get_limit_text(
                self.env, reading.unit, reading.limit_type, reading.limit_min, reading.limit_max)

    @api.depends('value', 'limit_type', 'limit_min', 'limit_max')
    def _compute_is_out_of_range(self):
        for reading in self:
            reading.is_out_of_range = bool(reading.limit_type) and not is_within_limits(
                reading.value, reading.limit_type, reading.limit_min, reading.limit_max)

    @api.depends('equipment_id.name', 'value', 'unit', 'value_text')
    def _compute_display_name(self):
        for reading in self:
            name = reading.equipment_id.name or ''
            reading.display_name = (
                f"{name}: {reading._get_value_text()}" if reading.id or reading.value_text else name)

    def _get_value_text(self):
        self.ensure_one()
        unit = '%' if self.unit == 'polar' else dict(UNITS).get(self.unit, '')
        return f"{formatLang(self.env, self.value, digits=1)} {unit}".strip()

    @api.constrains('value', 'corrective_action', 'is_void')
    def _check_corrective_action(self):
        for reading in self:
            if reading.is_out_of_range and not reading.is_void and not (reading.corrective_action or '').strip():
                raise ValidationError(self.env._(
                    "%(record)s is out of range (%(limits)s). Write the corrective action: what you did "
                    "about it.", record=reading.display_name, limits=reading.limit_text))

    @api.onchange('value_text')
    def _onchange_value_text(self):
        if self.value_text:
            try:
                self.value = parse_number(self.env, self.value_text)
            except ValidationError as error:
                return {'warning': {'title': self.env._("Check the value"), 'message': error.args[0]}}

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._food_read_typed(vals, 'value', 'value_text', is_new=True) for vals in vals_list]
        if any(vals.get('value') is None for vals in vals_list):
            raise ValidationError(self.env._("Write the value that you have measured. If it is zero, write 0."))
        readings = super().create(vals_list)
        readings._open_incidents()
        readings.site_id._close_reminder()
        return readings

    def write(self, vals):
        vals = self._food_read_typed(vals, 'value', 'value_text')
        before = {reading: reading.display_name for reading in self}
        result = super().write(vals)
        self._open_incidents()
        if 'value' in vals or 'is_void' in vals:
            for reading in self:
                for incident in reading.sudo().incident_ids:
                    incident.message_post(body=self.env._(
                        "The reading has been corrected. Before: %(old)s. Now: %(new)s.",
                        old=before[reading],
                        new=self.env._("registered by mistake") if reading.is_void else reading.display_name))
        return result

    def _open_incidents(self):
        for reading in self:
            if reading.is_out_of_range and not reading.is_void and not reading.incident_ids:
                reading._food_create_incident(
                    self.env._("%(record)s (%(limits)s)", record=reading.display_name, limits=reading.limit_text),
                    'reading_id')
