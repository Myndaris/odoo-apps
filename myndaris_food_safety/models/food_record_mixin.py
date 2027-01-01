import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date, format_datetime, formatLang

LATE_AFTER = timedelta(hours=1)
CLOCK_TOLERANCE = timedelta(minutes=10)


def parse_number(env, text):
    """The number typed by a person, with a comma or a point, such as "-18,5"."""
    match = re.fullmatch(r'([-\u2212]?)\s*(\d{1,3}(?:[.,]\d{0,2})?)', text.strip())
    if not match:
        raise ValidationError(env._("\"%s\" is not a number. Write it like this: 3.5", text))
    value = float(match[2].replace(',', '.'))
    return -value if match[1] else value


class FoodRecordMixin(models.AbstractModel):
    """A hygiene record: who, when and where. Once saved it can only be corrected, never silently
    changed: every correction keeps the previous value, the reason, the person and the time."""
    _name = 'myndaris.food.record.mixin'
    _description = "Food Safety Record"

    # Fields that a correction can change. All the others are fixed when the record is created.
    _food_correctable = ('date', 'staff_id', 'is_void', 'note')
    # Fields that the server fills in: the values sent by a client are ignored.
    _food_automatic = ('user_id', 'done_by', 'company_id')

    site_id = fields.Many2one(
        'myndaris.food.site', "Premises", required=True, index=True, ondelete='restrict',
        default=lambda self: self.env['myndaris.food.site']._get_default_site())
    company_id = fields.Many2one(related='site_id.company_id', store=True, index=True)
    date = fields.Datetime("Date", required=True, index=True, default=fields.Datetime.now, copy=False)
    staff_id = fields.Many2one(
        'myndaris.food.staff', "Staff member", ondelete='restrict', copy=False,
        help="Leave it empty if you do it yourself with your own user.")
    user_id = fields.Many2one('res.users', "Registered with the user", ondelete='restrict', readonly=True, copy=False)
    done_by = fields.Char("Done by", compute='_compute_done_by', store=True, precompute=True)
    note = fields.Text("Notes")
    is_void = fields.Boolean(
        "Registered by mistake", copy=False,
        help="The record is kept, but it no longer counts as done.")
    is_late = fields.Boolean(
        "Registered later", compute='_compute_is_late',
        help="It was typed in more than one hour after the date it shows.")
    correcting = fields.Boolean("Correct this record", store=False)
    correction_reason = fields.Char("Reason for the correction", store=False)
    correction_ids = fields.One2many('myndaris.food.correction', 'res_id', "Corrections", readonly=True)
    is_corrected = fields.Boolean("Corrected", compute='_compute_is_corrected')
    can_correct = fields.Boolean(compute='_compute_can_correct')

    # The names are copied: the record must not change if the staff list changes.
    @api.depends('staff_id', 'user_id')
    def _compute_done_by(self):
        for record in self:
            record.done_by = record.staff_id.name or record.user_id.sudo().name

    @api.depends('date')
    def _compute_is_late(self):
        for record in self:
            record.is_late = bool(
                record.create_date and record.date and record.create_date - record.date > LATE_AFTER)

    @api.depends('correction_ids')
    def _compute_is_corrected(self):
        for record in self:
            record.is_corrected = bool(record.correction_ids)

    @api.depends('user_id')
    @api.depends_context('uid')
    def _compute_can_correct(self):
        is_manager = self.env.user.has_group('myndaris_food_safety.group_food_manager')
        for record in self:
            record.can_correct = is_manager or record.user_id == self.env.user

    @api.constrains('date')
    def _check_food_date(self):
        limit = fields.Datetime.now() + CLOCK_TOLERANCE
        if any(record.date > limit for record in self):
            raise ValidationError(self.env._("The date of a record cannot be in the future."))

    @api.constrains('staff_id', 'site_id')
    def _check_food_staff(self):
        for record in self:
            if record.staff_id.company_id and record.staff_id.company_id != record.company_id:
                raise ValidationError(self.env._("The staff member belongs to another company."))

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [
            {
                **{name: value for name, value in vals.items()
                   if name not in self._food_automatic and name not in ('correcting', 'correction_reason')},
                'user_id': self.env.uid,
            }
            for vals in vals_list
        ]
        return super().create(vals_list)

    def write(self, vals):
        vals = dict(vals)
        reason = (vals.pop('correction_reason', None) or '').strip()
        vals.pop('correcting', None)
        # Discussions and activities are not part of the record itself
        names = [name for name in vals if not name.startswith(('message_', 'activity_'))]
        fixed = [name for name in names if name not in self._food_correctable]
        if fixed:
            labels = ", ".join(self._fields[name]._description_string(self.env) or name for name in fixed if name in self._fields)
            raise UserError(self.env._(
                "A saved record keeps this data as it was: %s. If it is wrong, mark the record as "
                "registered by mistake and create a new one.", labels or ", ".join(fixed)))
        before = [(record, name, record._food_text(name)) for record in self for name in names]
        result = self._food_write(vals)
        corrections, changed = [], set()
        for record, name, old in before:
            new = record._food_text(name)
            if old != new:
                changed.add(name)
                corrections.append({
                    'res_model': self._name,
                    'res_id': record.id,
                    'record_name': record.with_context(myndaris_food_show_area=True).display_name,
                    'record_date': record.date,
                    'site_id': record.site_id.id,
                    'field_label': self._fields[name]._description_string(self.env),
                    'old_value': old,
                    'new_value': new,
                    'reason': reason,
                    'user_id': self.env.uid,
                })
        if corrections:
            if self._food_needs_reason(changed) and not reason:
                raise UserError(self.env._(
                    "To correct a saved record, write the reason. The previous value is kept in the "
                    "list of corrections."))
            # sudo: nobody can create, change or delete corrections by hand
            self.env['myndaris.food.correction'].sudo().create(corrections)
            self.invalidate_recordset(['correction_ids', 'is_corrected'])
        return result

    def _food_needs_reason(self, names):
        """Whether the change of these fields has to be explained."""
        return True

    def _food_read_typed(self, vals, number, text, is_new=False):
        """Replace the text typed in a form by its number. Odoo turns an empty number into 0, so the
        forms ask for a text: what nobody has typed is never saved as a measurement."""
        is_empty = text in vals or vals.get(number) is False
        vals = dict(vals)
        typed = (vals.pop(text, None) or '').strip()
        if typed:
            vals[number] = parse_number(self.env, typed)
        elif is_new and is_empty:
            vals.pop(number, None)
        return vals

    def _food_write(self, vals):
        """The normal write, for the changes that the module makes itself."""
        return super().write(vals)

    def _food_text(self, name):
        """The value of a field as text, to keep it in the list of corrections."""
        self.ensure_one()
        field, value = self._fields[name], self[name]
        if field.type == 'boolean':
            return self.env._("Yes") if value else self.env._("No")
        if field.type == 'many2one':
            return value.sudo().display_name or ''
        if field.type == 'float':
            return formatLang(self.env, value, digits=1)
        if not value:
            return ''
        if field.type == 'selection':
            return dict(field._description_selection(self.env)).get(value, value)
        if field.type == 'datetime':
            return format_datetime(self.env, value, tz=self.site_id._get_tz_name(), dt_format='short')
        if field.type == 'date':
            return format_date(self.env, value)
        return str(value)

    def _food_create_incident(self, name, link_field):
        """Open an incident from a record with a problem, and tell the person in charge."""
        self.ensure_one()
        return self.env['myndaris.food.incident'].create({
            'name': name,
            'site_id': self.site_id.id,
            'date': self.date,
            'staff_id': self.staff_id.id,
            'corrective_action': self.corrective_action,
            link_field: self.id,
        })
