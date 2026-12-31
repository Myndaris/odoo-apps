import json
import re
import unicodedata
import uuid

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import get_lang
from odoo.tools.translate import html_translate

from ..tools import formula as formula_tools
from ..tools.formula import FormulaError

CODE_RE = re.compile(r'[a-z][a-z0-9_]*')
COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
NBSP = '\N{NO-BREAK SPACE}'


class MyndarisCalculator(models.Model):
    _name = 'myndaris.calculator'
    _description = "Website Calculator"
    _inherit = ['website.seo.metadata', 'website.published.multi.mixin']
    _order = 'sequence, id'

    name = fields.Char("Title", required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    intro = fields.Text("Introduction", translate=True, help="A short text under the title.")
    note = fields.Text(
        "Small Print", translate=True,
        help="A short text under the results, for example that the price is only an estimate.")
    accent_color = fields.Char(
        "Color", help="Color of the results and the buttons. Leave it empty to use the main color of your website.")
    currency_id = fields.Many2one(
        'res.currency', required=True, default=lambda self: self.env.company.currency_id,
        help="Used by the results shown as an amount of money.")
    field_ids = fields.One2many(
        'myndaris.calculator.field', 'calculator_id', string="Fields", copy=True)
    result_ids = fields.One2many(
        'myndaris.calculator.result', 'calculator_id', string="Results", copy=True)
    names_help = fields.Html("Names for the Formulas", compute='_compute_names_help')
    allow_print = fields.Boolean("Print Button", default=True, help="The visitor can print the result, or save it as a PDF.")
    page_content = fields.Html(
        translate=html_translate, sanitize_overridable=True, sanitize_attributes=False, sanitize_form=False,
        help="What you add under the calculator on its own page, with the website editor.")

    contact_enabled = fields.Boolean(
        "Contact Form", default=True,
        help="The visitor can send you the result with a name, an email address and a message.")
    contact_button = fields.Char(
        "Button", translate=True, default=lambda self: self.env._("Request a quote"))
    contact_thanks = fields.Text(
        "Message After Sending", translate=True,
        default=lambda self: self.env._("Thank you! We have received your request and will contact you soon."))
    contact_privacy = fields.Text(
        "Privacy Note", translate=True,
        default=lambda self: self.env._("We will only use your details to answer this request."),
        help="Shown next to the button that sends the form.")
    contact_privacy_url = fields.Char(
        "Privacy Policy", help="Address of the page with your privacy policy, for example /privacy. It is linked from the form.")
    user_id = fields.Many2one(
        'res.users', string="Responsible", domain=[('share', '=', False)],
        default=lambda self: self.env.user if self.env.user._is_internal() else False,
        groups='base.group_user',
        help="Receives every request in Odoo or by email, as chosen in the preferences of this user.")
    is_crm_installed = fields.Boolean(compute='_compute_is_crm_installed')
    create_opportunity = fields.Boolean(
        "Create an Opportunity", default=True, help="Every request also creates an opportunity in the CRM app.")
    request_ids = fields.One2many('myndaris.calculator.request', 'calculator_id', groups='base.group_user')
    request_count = fields.Integer("Requests", compute='_compute_request_count', groups='base.group_user')

    # === COMPUTES === #

    @api.depends('name')
    def _compute_website_url(self):
        super()._compute_website_url()
        for calculator in self:
            if calculator.id:
                calculator.website_url = f"/calculator/{self.env['ir.http']._slug(calculator)}"

    @api.depends('field_ids.code', 'field_ids.label', 'field_ids.sequence')
    def _compute_names_help(self):
        for calculator in self:
            calculator.names_help = Markup(' ').join(
                Markup('<span class="text-nowrap me-3"><code>%s</code> %s</span>') % (field.code, field.label or '')
                for field in calculator.field_ids.sorted('sequence') if field.code
            )

    def _compute_is_crm_installed(self):
        self.is_crm_installed = 'crm.lead' in self.env

    @api.depends('request_ids')
    def _compute_request_count(self):
        counts = dict(self.env['myndaris.calculator.request']._read_group(
            [('calculator_id', 'in', self.ids)], ['calculator_id'], ['__count']))
        for calculator in self:
            calculator.request_count = counts.get(calculator._origin, 0)

    # === CONSTRAINTS === #

    @api.constrains('accent_color')
    def _check_accent_color(self):
        for calculator in self:
            if calculator.accent_color and not COLOR_RE.fullmatch(calculator.accent_color):
                raise ValidationError(self.env._("Write the color as in #1A5FB4, or leave it empty."))

    @api.constrains('contact_privacy_url')
    def _check_contact_privacy_url(self):
        for calculator in self:
            url = calculator.contact_privacy_url
            if url and not re.match(r'(https?://|/(?!/))', url):
                raise ValidationError(self.env._(
                    "The address of the privacy policy must start with / or with https://"))

    def _check_formulas(self):
        """ Check the names and the formulas all together: each one depends on the others.

        It is not a constraint because the fields and results of a form are saved one by one, and
        the formulas may be wrong until the last one is saved.
        """
        for calculator in self:
            codes = set()
            for line in [*calculator.field_ids.sorted('sequence'), *calculator.result_ids.sorted('sequence')]:
                code = line.code or ''
                if not CODE_RE.fullmatch(code) or code in formula_tools.FUNCTIONS:
                    raise ValidationError(self.env._(
                        "“%(name)s” cannot be the name of “%(label)s” in the formulas. Use only small letters "
                        "without accents, numbers and _, start with a letter, and do not use the name of a function.",
                        name=code, label=line.label))
                if code in codes:
                    raise ValidationError(self.env._(
                        "Two fields or results have the same name for the formulas: “%s”. Change one of them.", code))
                formula = line._get_formula()
                if formula:
                    try:
                        tree = formula_tools.parse(formula)
                        for name in sorted(formula_tools.get_names(tree) - codes):
                            raise FormulaError('unknown_name', name)
                    except FormulaError as error:
                        raise ValidationError(self.env._(
                            "The formula of “%(label)s” is not right. %(reason)s",
                            label=line.label, reason=self._get_formula_error(error))) from None
                codes.add(code)

    # === CRUD === #

    @api.model_create_multi
    def create(self, vals_list):
        calculators = super(MyndarisCalculator, self.with_context(myndaris_calculator_saving=True)).create(vals_list)
        calculators = calculators.with_env(self.env)
        calculators._check_formulas()
        return calculators

    def write(self, vals):
        result = super(MyndarisCalculator, self.with_context(myndaris_calculator_saving=True)).write(vals)
        if 'field_ids' in vals or 'result_ids' in vals:
            self._check_formulas()
        return result

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for calculator, vals in zip(self, vals_list):
                vals['name'] = self.env._("%s (copy)", calculator.name)
        return vals_list

    # === ACTIONS === #

    def action_view_requests(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_calculator.calculator_request_action')
        action['domain'] = [('calculator_id', '=', self.id)]
        action['context'] = {}
        return action

    # === FORMULAS === #

    def _get_formula_error(self, error):
        """ Explain to the user what is wrong in a formula.

        :param FormulaError error:
        :rtype: str
        """
        _ = self.env._
        if error.text == ',' and error.code == 'unexpected':
            return _("There is a comma where it is not expected. For decimals use a point, as in 1.5.")
        if error.text == '%':
            return _("The character “%” is not allowed. Write a percentage as a decimal number: 21% is 0.21.")
        return {
            'empty': _("Write a formula."),
            'too_long': _("It is too long or too complicated. Split it into several results."),
            'character': _("The character “%s” is not allowed.", error.text),
            'incomplete': _("Something is missing at the end."),
            'unexpected': _("“%s” is not expected there. Check the signs, commas and parentheses around it.", error.text),
            'parenthesis': _("A closing parenthesis is missing."),
            'unknown_name': _("There is no field or previous result with the name “%s”.", error.text),
            'unknown_function': _("There is no function with the name “%(name)s”. You can use: %(functions)s.",
                                  name=error.text, functions=', '.join(formula_tools.FUNCTIONS)),
            'function_alone': _("“%s” is a function: write its values between parentheses.", error.text),
            'arguments': _("The number of values between the parentheses of “%s” is not right.", error.text),
            'division': _("Division by zero. You can avoid it with: if(b = 0, 0, a / b)."),
            'no_value': _("“%s” has no result.", error.text),
        }.get(error.code, _("The result is too big or is not a valid number."))

    def _calculate(self, inputs=None):
        """ Calculate the results. ``calculator_card.js`` does the same in the browser.

        :param dict inputs: what the visitor wrote or chose by name of field; without it, what the
                            calculator shows at first
        :return: a dict with:
                 - answers: tuples (field, text), without the fields that are not shown
                 - results: tuples (result, number), None as number if it cannot be calculated
                 - errors: messages by name of field
        """
        self.ensure_one()
        numbers, answers, results, errors = {}, [], [], {}
        for field in self.field_ids.sorted('sequence'):
            if not field._is_shown(numbers):
                numbers[field.code] = 0.0
                continue
            raw = field._get_initial_input() if inputs is None else inputs.get(field.code)
            number = field._read_input(raw)
            if number is None:
                errors[field.code] = field._get_input_error()
            else:
                answers.append((field, field._format_answer(raw, number)))
            numbers[field.code] = number
        for result in self.result_ids.sorted('sequence'):
            try:
                number = formula_tools.evaluate(formula_tools.parse(result.formula), numbers)
            except FormulaError:
                number = None
            numbers[result.code] = number
            results.append((result, number))
        return {'answers': answers, 'results': results, 'errors': errors}

    def _format_number(self, number, decimals):
        """ Write a number as in the language of the page. ``formula.js`` does the same in the browser. """
        # sudo: languages are public data.
        lang = self.env['res.lang'].sudo()._lang_get(get_lang(self.env).code)
        number = formula_tools.round_half_up(number, decimals) + 0.0
        return lang.format(f'%.{decimals}f', number, grouping=True)

    # === WEBSITE === #

    def _default_website_meta(self):
        meta = super()._default_website_meta()
        if self.intro:
            meta['default_opengraph']['og:description'] = meta['default_meta_description'] = self.intro
        return meta

    @api.model
    def _get_block_calculator(self, website):
        """ Return the calculator of a block that has just been added to a page: a published one if possible. """
        return self.search(website.website_domain(), order='is_published desc, sequence, id', limit=1)

    def _get_card_values(self, website, is_page=False):
        """ Return all that the template of the calculator needs, and the data for the browser. """
        self.ensure_one()
        lang = get_lang(self.env)
        calculation = self._calculate()
        shown = {field for field, _text in calculation['answers']}
        fields_list = self.field_ids.sorted('sequence')
        results = [{
            'code': result.code,
            'label': result.label,
            'text': result._format_result(number),
            'is_main': result.display == 'main',
        } for result, number in calculation['results'] if result.display != 'hidden']
        _ = self.env._
        config = {
            'fields': [field._get_browser_values() for field in fields_list],
            'results': [result._get_browser_values() for result in self.result_ids.sorted('sequence')],
            'decimal_point': lang.decimal_point,
            'thousands_sep': lang.thousands_sep or '',
            'grouping': json.loads(lang.grouping),
            'website': website.name,
            'texts': {
                'invalid': _("This value is not valid."),
                'yes': _("Yes"),
                'no': _("No"),
                'answers': _("Your answers"),
                'results': _("Result"),
                'failed': _("It could not be sent. Please reload the page and try again."),
            },
        }
        return {
            'calculator': self,
            'uid': f'myndaris_calculator_{uuid.uuid4().hex[:8]}',
            'config': json.dumps(config),
            'style': self._get_style(),
            'is_page': is_page,
            'has_credit': website.myndaris_calculator_credit,
            'fields': [{
                'code': field.code,
                'record': field,
                'initial': field._get_initial_input(),
                'is_shown': field in shown,
            } for field in fields_list],
            'main_results': [result for result in results if result['is_main']],
            'results': [result for result in results if not result['is_main']],
        }

    def _get_style(self):
        """ Return the colors of this calculator as CSS variables, with a readable color for the text. """
        if not self.accent_color:
            return False
        channels = [int(self.accent_color[start:start + 2], 16) / 255 for start in (1, 3, 5)]
        # Relative luminance and contrast, as defined by the WCAG.
        red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
        text = '#ffffff' if 1.05 / (luminance + 0.05) >= 4.5 else '#000000'
        return f'--myndaris-calculator-accent: {self.accent_color}; --myndaris-calculator-accent-text: {text};'

    # === HELPERS === #

    @api.model
    def _make_code(self, label, taken):
        """ Turn a label into a name for the formulas that is not used yet: "Área (m²)" is ``area_m2``.

        :param str label:
        :param set taken: names already used
        """
        text = unicodedata.normalize('NFKD', label or '').encode('ascii', 'ignore').decode().lower()
        code = re.sub(r'[^a-z0-9]+', '_', text).strip('_')[:40].strip('_')
        if not code or code[0].isdigit():
            code = f'n_{code}'.strip('_')
        base, number = code, 1
        while code in taken or code in formula_tools.FUNCTIONS:
            number += 1
            code = f'{base}_{number}'
        return code
