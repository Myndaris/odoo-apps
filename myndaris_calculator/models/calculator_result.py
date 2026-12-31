from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import formula as formula_tools
from ..tools.formula import FormulaError
from .calculator import NBSP

MAX_DECIMALS = 6


class MyndarisCalculatorResult(models.Model):
    _name = 'myndaris.calculator.result'
    _inherit = ['myndaris.calculator.line']
    _description = "Result of a Website Calculator"

    formula = fields.Char(
        required=True,
        help="Use the names of the fields and of the results above this one, for example: area * price")
    result_type = fields.Selection([
        ('number', "Number"),
        ('currency', "Money"),
    ], string="Format", required=True, default='number')
    decimals = fields.Integer(default=2)
    display = fields.Selection([
        ('main', "Large"),
        ('normal', "Normal"),
        ('hidden', "Hidden"),
    ], string="Show As", required=True, default='normal',
        help="Large: the main result. Normal: a line under it. Hidden: only used by the formulas below it. "
             "It is not shown, but a person with technical knowledge can read its formula and its value in the page.")
    preview = fields.Char(
        "With the Initial Values", compute='_compute_preview',
        help="The result with the values that the calculator shows at first, to check the formula.")
    has_error = fields.Boolean(compute='_compute_preview')

    @api.depends(
        'formula', 'code', 'result_type', 'decimals', 'unit', 'sequence',
        'calculator_id.currency_id',
        'calculator_id.result_ids.code', 'calculator_id.result_ids.formula', 'calculator_id.result_ids.sequence',
        'calculator_id.field_ids.code', 'calculator_id.field_ids.field_type', 'calculator_id.field_ids.sequence',
        'calculator_id.field_ids.default_value', 'calculator_id.field_ids.visible_if',
        'calculator_id.field_ids.checked_by_default', 'calculator_id.field_ids.checked_value',
        'calculator_id.field_ids.choice_ids.value', 'calculator_id.field_ids.choice_ids.is_default',
        'calculator_id.field_ids.choice_ids.sequence')
    def _compute_preview(self):
        for result in self:
            result.has_error = False
            result.preview = False
            calculator = result.calculator_id
            if not result.formula:
                continue
            numbers = {}
            for field in calculator.field_ids.sorted('sequence'):
                numbers[field.code] = field._read_input(field._get_initial_input()) if field._is_shown(numbers) else 0.0
            for previous in calculator.result_ids.sorted('sequence'):
                if previous == result or previous._origin == result._origin != self.browse():
                    break
                numbers[previous.code] = previous._try_formula(numbers)[0]
            number, error = result._try_formula(numbers)
            result.has_error = bool(error)
            result.preview = calculator._get_formula_error(error) if error else result._format_result(number)

    @api.constrains('decimals')
    def _check_decimals(self):
        for result in self:
            if not 0 <= result.decimals <= MAX_DECIMALS:
                raise ValidationError(self.env._("The decimals must be between 0 and %s.", MAX_DECIMALS))

    def _get_formula(self):
        return self.formula

    def _try_formula(self, numbers):
        """ Return the result and the error of the formula: one of them is None. """
        try:
            tree = formula_tools.parse(self.formula)
            for name in sorted(formula_tools.get_names(tree) - set(numbers)):
                raise FormulaError('unknown_name', name)
            return formula_tools.evaluate(tree, numbers), None
        except FormulaError as error:
            return None, error

    def _get_affixes(self):
        if self.result_type != 'currency':
            return super()._get_affixes()
        currency = self.calculator_id.currency_id
        suffix = f'{NBSP}{self.unit}' if self.unit else ''
        if currency.position == 'before':
            return currency.symbol + NBSP, suffix
        return '', NBSP + currency.symbol + suffix

    def _format_result(self, number):
        if number is None:
            return '—'
        decimals = max(0, min(MAX_DECIMALS, self.decimals))
        return self._add_unit(self.calculator_id._format_number(number, decimals))

    def _get_browser_values(self):
        """ Return what the browser needs to know about the result to calculate it. """
        prefix, suffix = self._get_affixes()
        return {
            'code': self.code,
            # The labels of the hidden results are only for the company.
            'label': self.label if self.display != 'hidden' else '',
            'display': self.display,
            'formula': formula_tools.parse(self.formula),
            'decimals': self.decimals,
            'prefix': prefix,
            'suffix': suffix,
        }
