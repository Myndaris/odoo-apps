from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, formatLang

UNITS = [('c', "°C"), ('f', "°F"), ('polar', "% polar compounds")]
LIMIT_TYPES = [('max', "At most"), ('min', "At least"), ('between', "Between")]
# Starting limits for each type of equipment and unit. They are only a suggestion and can be changed:
# the business sets its own plan. Figures from the Spanish rules for retail food, which follow the
# European ones: Real Decreto 1021/2022, art. 4.1, and Real Decreto 1086/2020, art. 30
# (https://www.boe.es/eli/es/rd/2022/12/13/1021). In °F, their usual equivalents. Polar compounds of the
# frying oil: Orden de 26 de enero de 1989, art. 6.3 (https://www.boe.es/buscar/act.php?id=BOE-A-1989-2265).
SUGGESTED_LIMITS = {
    ('fridge', 'c'): ('between', 0, 4),
    ('fridge', 'f'): ('between', 32, 39),
    ('freezer', 'c'): ('max', 0, -18),
    ('freezer', 'f'): ('max', 0, 0),
    ('display', 'c'): ('between', 0, 4),
    ('display', 'f'): ('between', 32, 39),
    ('hot', 'c'): ('min', 63, 0),
    ('hot', 'f'): ('min', 145, 0),
    ('oil', 'polar'): ('max', 0, 25),
}


def is_within_limits(value, limit_type, limit_min, limit_max):
    """Whether a value respects its limits. Without limits, any value is right."""
    if limit_type in ('min', 'between') and float_compare(value, limit_min, precision_digits=1) < 0:
        return False
    return not (limit_type in ('max', 'between') and float_compare(value, limit_max, precision_digits=1) > 0)


def get_limit_text(env, unit, limit_type, limit_min, limit_max):
    """The limits in words, such as "0.0 to 4.0 °C"."""
    unit = '%' if unit == 'polar' else dict(UNITS).get(unit, '')
    low, high = formatLang(env, limit_min, digits=1), formatLang(env, limit_max, digits=1)
    if limit_type == 'max':
        return env._("At most %(value)s %(unit)s", value=high, unit=unit)
    if limit_type == 'min':
        return env._("At least %(value)s %(unit)s", value=low, unit=unit)
    if limit_type == 'between':
        return env._("%(low)s to %(high)s %(unit)s", low=low, high=high, unit=unit)
    return ''


class FoodEquipment(models.Model):
    _name = 'myndaris.food.equipment'
    _description = "Food Safety Equipment"
    _inherit = ['myndaris.food.schedule.mixin']
    _order = 'site_id, sequence, id'

    name = fields.Char("Name", required=True, translate=True, copy=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    site_id = fields.Many2one(
        'myndaris.food.site', "Premises", required=True, index=True, ondelete='cascade',
        default=lambda self: self.env['myndaris.food.site']._get_default_site())
    company_id = fields.Many2one(related='site_id.company_id', store=True, index=True)
    equipment_type = fields.Selection([
        ('fridge', "Fridge or cold room"),
        ('freezer', "Freezer"),
        ('display', "Refrigerated display"),
        ('hot', "Hot holding"),
        ('oil', "Frying oil"),
        ('other', "Other"),
    ], "Type", required=True, default='fridge')
    unit = fields.Selection(UNITS, "Unit", required=True, default='c')
    limit_type = fields.Selection(LIMIT_TYPES, "Limit", required=True, default='between')
    limit_min = fields.Float("Lowest value", digits=(6, 1))
    limit_max = fields.Float("Highest value", digits=(6, 1), default=4)
    limit_text = fields.Char("Limits", compute='_compute_limit_text')
    instructions = fields.Text(
        "Instructions", translate=True,
        help="Shown on the Today screen, for example where to place the thermometer.")
    reading_ids = fields.One2many('myndaris.food.reading', 'equipment_id', "Readings")

    @api.depends('unit', 'limit_type', 'limit_min', 'limit_max')
    @api.depends_context('lang')
    def _compute_limit_text(self):
        for item in self:
            item.limit_text = get_limit_text(self.env, item.unit, item.limit_type, item.limit_min, item.limit_max)

    @api.constrains('limit_type', 'limit_min', 'limit_max')
    def _check_limits(self):
        for item in self:
            if item.limit_type == 'between' and item.limit_min > item.limit_max:
                raise ValidationError(self.env._("The lowest value cannot be above the highest one."))

    @api.onchange('equipment_type')
    def _onchange_equipment_type(self):
        if self.equipment_type == 'oil':
            self.unit = 'polar'
        elif self.unit == 'polar':
            self.unit = 'c'
        self._onchange_unit()

    @api.onchange('unit')
    def _onchange_unit(self):
        # Without a suggestion the limit is left empty, so that nobody keeps the one of something else
        self.limit_type, self.limit_min, self.limit_max = SUGGESTED_LIMITS.get(
            (self.equipment_type, self.unit), (False, 0, 0))

    def write(self, vals):
        moved = self.filtered(lambda item: 'site_id' in vals and item.site_id.id != vals['site_id'])
        # sudo: count all the readings, whoever registered them
        if moved and self.env['myndaris.food.reading'].sudo().search_count([('equipment_id', 'in', moved.ids)], limit=1):
            raise UserError(self.env._(
                "This equipment already has readings. Archive it and create a new one in the other premises."))
        return super().write(vals)

    def action_open_readings(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_food_safety.action_food_reading_graph')
        return {
            **action,
            'domain': [('equipment_id', '=', self.id)],
            # By hours, so that each reading is a point and no peak is hidden in the figure of the day
            'context': {
                'default_equipment_id': self.id, 'search_default_valid': 1, 'graph_groupbys': ['date:hour']},
        }
