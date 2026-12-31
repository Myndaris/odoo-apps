import math
from decimal import Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import formula as formula_tools
from ..tools.formula import FormulaError
from .calculator import NBSP

# No calculator needs bigger numbers, and all of them are exact in a computer.
MAX_NUMBER = 1e12
NUMBER_DIGITS = (16, 4)


class MyndarisCalculatorLine(models.AbstractModel):
    """ What the fields and the results have in common: a label for the visitor and a name for the formulas. """
    _name = 'myndaris.calculator.line'
    _description = "Line of a Website Calculator"
    _order = 'sequence, id'
    _rec_name = 'label'

    calculator_id = fields.Many2one('myndaris.calculator', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    label = fields.Char(required=True, translate=True, help="The text that the visitor sees.")
    code = fields.Char(
        "Name in Formulas", required=True,
        help="How the formulas call it. It is made from the label, and you can change it.")
    unit = fields.Char(translate=True, help="Shown after the number, for example m², kg or hours.")

    @api.onchange('label')
    def _onchange_label(self):
        if self.label and not self.code:
            self.code = self.env['myndaris.calculator']._make_code(self.label, self._get_other_codes())

    def _get_other_codes(self):
        calculator = self.calculator_id
        return {line.code for line in [*calculator.field_ids, *calculator.result_ids] if line != self and line.code}

    def _get_formula(self):
        """ Return the formula of this line, if it has one. """
        raise NotImplementedError

    @api.model_create_multi
    def create(self, vals_list):
        Calculator = self.env['myndaris.calculator']
        for vals in vals_list:
            if not vals.get('code'):
                calculator = Calculator.browse(vals.get('calculator_id'))
                taken = {line.code for line in [*calculator.field_ids, *calculator.result_ids]}
                taken |= {other['code'] for other in vals_list if other.get('code')}
                vals['code'] = Calculator._make_code(vals.get('label'), taken)
            else:
                vals['code'] = vals['code'].strip().lower()
        lines = super().create(vals_list)
        self._check_formulas_of(lines.calculator_id)
        return lines

    def write(self, vals):
        if vals.get('code'):
            vals = {**vals, 'code': vals['code'].strip().lower()}
        calculators = self.calculator_id
        result = super().write(vals)
        self._check_formulas_of(calculators | self.calculator_id)
        return result

    def unlink(self):
        calculators = self.calculator_id
        result = super().unlink()
        self._check_formulas_of(calculators)
        return result

    @api.model
    def _check_formulas_of(self, calculators):
        """ Check the formulas, unless a calculator is being saved: it does it itself at the end. """
        if not self.env.context.get('myndaris_calculator_saving'):
            calculators.exists()._check_formulas()

    def _add_unit(self, text):
        prefix, suffix = self._get_affixes()
        return f'{prefix}{text}{suffix}'

    def _get_affixes(self):
        """ Return what goes before and after the number. """
        if not self.unit:
            return '', ''
        return '', self.unit if self.unit.startswith('%') else NBSP + self.unit


class MyndarisCalculatorField(models.Model):
    _name = 'myndaris.calculator.field'
    _inherit = ['myndaris.calculator.line']
    _description = "Field of a Website Calculator"

    field_type = fields.Selection([
        ('number', "Number"),
        ('slider', "Slider"),
        ('buttons', "Choice with buttons"),
        ('list', "Choice in a list"),
        ('checkbox', "Checkbox"),
    ], string="Type", required=True, default='number')
    help_text = fields.Char("Help", translate=True, help="A short explanation under the field.")
    default_value = fields.Float("Initial Value", digits=NUMBER_DIGITS, default=1)
    min_value = fields.Float("Minimum", digits=NUMBER_DIGITS)
    max_value = fields.Float(
        "Maximum", digits=NUMBER_DIGITS,
        help="In a number, leave it at 0 if there is no maximum.")
    step = fields.Float(
        digits=NUMBER_DIGITS, default=1,
        help="How much the number changes each time it goes up or down. For example, 0.5 to move by halves.")
    checked_by_default = fields.Boolean("Ticked at First")
    checked_value = fields.Float(
        "Value when Ticked", digits=NUMBER_DIGITS, default=1,
        help="What it is worth in the formulas when it is ticked, for example its price. When it is not, it is 0.")
    choice_ids = fields.One2many('myndaris.calculator.choice', 'field_id', string="Choices", copy=True)
    visible_if = fields.Char(
        "Show Only If",
        help="A condition with the fields above this one, for example: rooms > 1. While it is not met, the "
             "field is hidden and counts as 0. Leave it empty to show it always.")

    @api.onchange('field_type')
    def _onchange_field_type(self):
        if self.field_type == 'slider' and self.max_value <= self.min_value:
            self.max_value = self.min_value + 100

    @api.constrains('field_type', 'default_value', 'min_value', 'max_value', 'step')
    def _check_numbers(self):
        for field in self:
            if field.field_type not in ('number', 'slider'):
                continue
            if any(abs(number) > MAX_NUMBER for number in (field.default_value, field.min_value, field.max_value)):
                raise ValidationError(self.env._("The numbers of “%s” are too big.", field.label))
            if field.step <= 0:
                raise ValidationError(self.env._("The step of “%s” must be greater than 0.", field.label))
            if field._has_maximum() and field.max_value <= field.min_value:
                raise ValidationError(self.env._("The maximum of “%s” must be greater than its minimum.", field.label))
            if field._read_input(field._get_initial_input()) is None:
                raise ValidationError(self.env._(
                    "The initial value of “%s” must be between its minimum and its maximum.", field.label))
            if field.field_type == 'slider':
                field._check_slider_steps()

    def _check_slider_steps(self):
        """ A slider only stops at its minimum plus a number of steps: the browser changes any other value. """
        for value, min_steps in ((self.max_value, 1), (self.default_value, 0)):
            steps = max(min_steps, round((value - self.min_value) / self.step))
            nearest = self.min_value + steps * self.step
            if self._to_input(nearest) != self._to_input(value):
                raise ValidationError(self.env._(
                    "The slider “%(label)s” starts at %(minimum)s and moves in steps of %(step)s, so it cannot "
                    "stop at %(value)s. The nearest value is %(nearest)s.",
                    label=self.label, minimum=self._format_quantity(self.min_value),
                    step=self._format_quantity(self.step), value=self._format_quantity(value),
                    nearest=self._format_quantity(nearest)))

    @api.constrains('field_type', 'choice_ids')
    def _check_choices(self):
        for field in self:
            if field.field_type in ('buttons', 'list') and not field.choice_ids:
                raise ValidationError(self.env._("Add at least one choice to “%s”.", field.label))

    def _get_formula(self):
        return self.visible_if and self.visible_if.strip()

    def _has_maximum(self):
        return self.field_type == 'slider' or bool(self.max_value)

    def _is_shown(self, numbers):
        """ Check the condition of the field.

        :param dict numbers: the numbers of the fields above it
        """
        formula = self._get_formula()
        if not formula:
            return True
        try:
            return formula_tools.is_true(formula_tools.evaluate(formula_tools.parse(formula), numbers))
        except FormulaError:
            return False

    def _get_initial_input(self):
        """ Return the initial value as the browser would send it. """
        if self.field_type in ('buttons', 'list'):
            choices = self.choice_ids.sorted('sequence')
            return str((choices.filtered('is_default') or choices)[:1].id)
        if self.field_type == 'checkbox':
            return '1' if self.checked_by_default else ''
        return self._to_input(self.default_value)

    @api.model
    def _to_input(self, number):
        """ Write a number for an HTML field: 2.50 is 2.5. """
        text = f'{number:.4f}'.rstrip('0').rstrip('.')
        return '0' if text == '-0' else text

    def _read_input(self, raw):
        """ Return the number of what the visitor wrote or chose, or None if it is not valid.

        :param str raw: it can be anything, because it comes from the browser
        """
        raw = raw if isinstance(raw, str) else ''
        if self.field_type == 'checkbox':
            return self.checked_value if raw else 0.0
        if self.field_type in ('buttons', 'list'):
            choice = self.choice_ids.filtered(lambda choice: str(choice.id) == raw)
            return choice.value if choice else None
        try:
            number = float(raw[:30])
        except ValueError:
            return None
        if not math.isfinite(number) or abs(number) > MAX_NUMBER:
            return None
        if number < self.min_value or (self._has_maximum() and number > self.max_value):
            return None
        return number

    def _get_input_error(self):
        if self.field_type not in ('number', 'slider'):
            return self.env._("Choose one of the options.")
        minimum = self._format_quantity(self.min_value)
        if self._has_maximum():
            return self.env._(
                "Write a number between %(minimum)s and %(maximum)s.",
                minimum=minimum, maximum=self._format_quantity(self.max_value))
        return self.env._("Write a number, %s or more.", minimum)

    def _format_quantity(self, number):
        decimals = max(0, -Decimal(self._to_input(number)).as_tuple().exponent)
        return self.calculator_id._format_number(number, decimals)

    def _format_answer(self, raw, number):
        """ Return what the visitor wrote or chose, to be read by a person. """
        if self.field_type == 'checkbox':
            return self.env._("Yes") if raw else self.env._("No")
        if self.field_type in ('buttons', 'list'):
            return self.choice_ids.filtered(lambda choice: str(choice.id) == raw).label
        return self._add_unit(self._format_quantity(number))

    def _get_browser_values(self):
        """ Return what the browser needs to know about the field for the live results. """
        formula = self._get_formula()
        prefix, suffix = self._get_affixes()
        values = {
            'code': self.code,
            'type': self.field_type,
            'label': self.label,
            'prefix': prefix,
            'suffix': suffix,
            'visible_if': formula_tools.parse(formula) if formula else None,
        }
        if self.field_type == 'checkbox':
            values['value'] = self.checked_value
        elif self.field_type in ('buttons', 'list'):
            values['choices'] = {str(choice.id): choice.value for choice in self.choice_ids}
        else:
            values.update(
                minimum=self.min_value,
                maximum=self.max_value if self._has_maximum() else MAX_NUMBER,
                error=self._get_input_error(),
            )
        return values


class MyndarisCalculatorChoice(models.Model):
    _name = 'myndaris.calculator.choice'
    _description = "Choice of a Website Calculator"
    _order = 'sequence, id'
    _rec_name = 'label'

    field_id = fields.Many2one('myndaris.calculator.field', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    label = fields.Char(required=True, translate=True)
    value = fields.Float(
        digits=NUMBER_DIGITS, help="What this choice is worth in the formulas, for example its price per square meter.")
    is_default = fields.Boolean("Chosen at First")
