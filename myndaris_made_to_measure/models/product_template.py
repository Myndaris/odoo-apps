import json
import math
import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare, float_round
from odoo.tools.misc import format_amount, formatLang, get_lang

# Metres in each unit and decimals kept, so that every measure is exact to the millimetre.
UNITS = {'mm': (0.001, 0), 'cm': (0.01, 1), 'm': (1.0, 3)}
MAX_STEPS = 100
MAX_MEASURE = 1000000
MAX_REFERENCE = 60
PRICE_FIELDS = {
    'list_price', 'mtm_enabled', 'mtm_pricing', 'mtm_uom', 'mtm_table', 'mtm_rate', 'mtm_min_billable',
    'mtm_min_width', 'mtm_max_width', 'mtm_min_height', 'mtm_max_height', 'mtm_billing_step', 'mtm_markup',
    'mtm_price_rounding', 'mtm_extra_ids',
}


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    mtm_enabled = fields.Boolean(
        "Made to Measure", help="The price depends on the width and the height that the customer asks for.",
    )
    mtm_pricing = fields.Selection(
        [
            ('table', "Price table by width and height"),
            ('area', "Price per square metre"),
            ('length', "Price per linear metre"),
        ],
        string="Price Calculation", default='table',
    )
    mtm_uom = fields.Selection(
        [('mm', "Millimetres (mm)"), ('cm', "Centimetres (cm)"), ('m', "Metres (m)")],
        string="Measures In", default='cm',
    )
    mtm_width_label = fields.Char(
        "Name of the Width", translate=True, help="Leave it empty to show Width. For example Line in an awning.",
    )
    mtm_height_label = fields.Char(
        "Name of the Height", translate=True, help="Leave it empty to show Height. For example Drop in a curtain.",
    )
    mtm_min_width = fields.Float("Minimum Width")
    mtm_max_width = fields.Float("Maximum Width")
    mtm_min_height = fields.Float("Minimum Height")
    mtm_max_height = fields.Float("Maximum Height")
    mtm_table = fields.Json("Price Table", groups='base.group_user')
    mtm_rate = fields.Float("Price per Metre", digits='Product Price', groups='base.group_user')
    mtm_min_billable = fields.Float(
        "Minimum Billed", groups='base.group_user',
        help="Smaller pieces are charged as if they had this area or this length.",
    )
    mtm_billing_step = fields.Float(
        "Round Measures Up To", groups='base.group_user',
        help="Only to calculate the price: 6 charges a glass of 71 x 50 cm as one of 72 x 54 cm. "
             "Leave it at zero to charge the exact measures.",
    )
    mtm_markup = fields.Float(
        "Markup (%)", groups='base.group_user',
        help="Raises the table or the price per metre, for example to use the price list of your supplier. "
             "It does not change the extras.",
    )
    mtm_price_rounding = fields.Float(
        "Round Price To", digits='Product Price', groups='base.group_user',
        help="1 rounds the price to whole units and 0.5 to halves. Leave it at zero to keep the exact price.",
    )
    mtm_extra_ids = fields.One2many('myndaris.mtm.extra', 'product_tmpl_id', "Extras", copy=True, groups='base.group_user')

    # -- Settings ------------------------------------------------------------------------------------------------------

    @api.constrains(
        'mtm_enabled', 'mtm_pricing', 'mtm_table', 'mtm_rate', 'mtm_min_billable', 'mtm_min_width', 'mtm_max_width',
        'mtm_min_height', 'mtm_max_height', 'mtm_billing_step', 'mtm_markup', 'mtm_price_rounding', 'type',
    )
    def _check_mtm_settings(self):
        for template in self.sudo().filtered('mtm_enabled'):
            error = template._mtm_get_settings_error()
            if error:
                raise ValidationError(self.env._(
                    "Made to measure, %(product)s: %(error)s", product=template.name, error=error,
                ))
            template.mtm_extra_ids._check_kind()

    def _mtm_get_settings_error(self):
        self.ensure_one()
        if self.type == 'combo':
            return self.env._("a combo cannot be made to measure.")
        if min(
            self.mtm_min_billable, self.mtm_billing_step, self.mtm_price_rounding,
            self.mtm_min_width, self.mtm_max_width, self.mtm_min_height, self.mtm_max_height,
        ) < 0 or self.mtm_markup < -100:
            return self.env._("the measures and the prices cannot be negative.")
        if self.mtm_pricing == 'table':
            error = self._mtm_get_table_error()
            if error:
                return error
        elif self.mtm_rate <= 0:
            return self.env._("enter the price per metre.")
        limits = self._mtm_get_limits()
        for low, high in limits.values():
            if self.mtm_pricing != 'table' and (not low or not high):
                return self.env._("enter the minimum and the maximum measures.")
            if float_compare(low, high, precision_digits=3) > 0:
                return self.env._("the minimum measure is larger than the maximum.")
        return ''

    def _mtm_get_table_error(self):
        widths, heights, prices = self._mtm_get_table()

        def are_numbers(values):
            return isinstance(values, list) and all(
                isinstance(value, (int, float)) and math.isfinite(value) and value >= 0 for value in values
            )

        if not widths or not heights:
            return self.env._("enter the price table.")
        if not are_numbers(widths) or not are_numbers(heights):
            return self.env._("the widths and the heights of the table must be numbers.")
        if len(widths) > MAX_STEPS or len(heights) > MAX_STEPS:
            return self.env._("the table cannot have more than %s widths or heights.", MAX_STEPS)
        for steps in (widths, heights):
            if steps[0] <= 0 or any(first >= second for first, second in zip(steps, steps[1:])):
                return self.env._("the widths and the heights of the table must go from smallest to largest.")
        if len(prices) != len(heights) or any(
            not isinstance(row, list) or len(row) != len(widths) or not are_numbers([price or 0 for price in row])
            for row in prices
        ):
            return self.env._("the prices of the table must be numbers, one for each width and height.")
        if not any(price for row in prices for price in row):
            return self.env._("enter at least one price in the table.")
        return ''

    @api.model_create_multi
    def create(self, vals_list):
        templates = super().create(vals_list)
        templates._mtm_update_list_price()
        return templates

    def write(self, vals):
        res = super().write(vals)
        if PRICE_FIELDS & vals.keys():
            self._mtm_update_list_price()
        return res

    def _mtm_update_list_price(self):
        """The sales price of these products is their lowest price, so that the lists, the shop and the price filters
        show a sensible amount."""
        for template in self.sudo().filtered('mtm_enabled'):
            price = template._mtm_get_price(*template._mtm_get_cheapest())
            if price and template.currency_id.compare_amounts(template.list_price, price['total']):
                template.list_price = price['total']

    # -- Measures ------------------------------------------------------------------------------------------------------

    def _mtm_get_table(self):
        """Widths, heights and rows of prices: `prices[height][width]`."""
        table = self.mtm_table if isinstance(self.mtm_table, dict) else {}
        return table.get('widths') or [], table.get('heights') or [], table.get('prices') or []

    def _mtm_get_extras(self):
        self.ensure_one()
        return self.sudo().mtm_extra_ids.filtered('active').sorted()

    def _mtm_get_default_options(self, extras):
        """Option selected from the start in each choice that has no answer among these extras."""
        default_options = self.env['myndaris.mtm.extra'].sudo()
        for choice, options in self._mtm_get_extras().filtered('choice_id').grouped('choice_id').items():
            if choice not in extras.sudo().choice_id:
                default_options |= options.filtered('is_default')[:1] or options[:1]
        return default_options

    def _mtm_get_limits(self):
        """Smallest and largest measures that can be ordered, in the unit of the product."""
        self.ensure_one()
        limits = {'width': (self.mtm_min_width, self.mtm_max_width)}
        if self.mtm_pricing != 'length':
            limits['height'] = (self.mtm_min_height, self.mtm_max_height)
        if self.mtm_pricing == 'table':
            widths, heights, _prices = self.sudo()._mtm_get_table()
            for name, steps in (('width', widths), ('height', heights)):
                low, high = limits[name]
                last = steps[-1] if steps else 0.0
                limits[name] = (low, min(high or last, last))
        return limits

    def _mtm_round(self, value):
        """Measure with the precision of the unit, or zero if it is not a sensible number."""
        self.ensure_one()
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < MAX_MEASURE:
            return 0.0
        return float_round(value, precision_digits=UNITS[self.mtm_uom][1])

    def _mtm_convert(self, value, uom):
        """Convert a measure kept in another unit to the unit of the product."""
        self.ensure_one()
        return self._mtm_round(value * UNITS[uom or self.mtm_uom][0] / UNITS[self.mtm_uom][0])

    def _mtm_format(self, value, digits=3):
        """Number in the language of the user, without useless zeros."""
        text = formatLang(self.env, value, digits=digits)
        point = get_lang(self.env).decimal_point
        return text.rstrip('0').rstrip(point) if point in text else text

    def _mtm_get_labels(self):
        self.ensure_one()
        return {
            'width': self.mtm_width_label or self.env._("Width"),
            'height': self.mtm_height_label or self.env._("Height"),
        }

    def _mtm_get_range_error(self, low, high):
        values = {'min': self._mtm_format(low), 'max': self._mtm_format(high), 'unit': self.mtm_uom}
        if low:
            return self.env._("It must be between %(min)s and %(max)s %(unit)s.", **values)
        return self.env._("It cannot be more than %(max)s %(unit)s.", **values)

    def _mtm_get_size_errors(self, width, height):
        """Reasons why this size cannot be ordered: `{'width' | 'height' | 'size': message}`.

        The measures are in the unit of the product.
        """
        self.ensure_one()
        template = self.sudo()
        errors = {}
        for name, (low, high) in template._mtm_get_limits().items():
            value = {'width': width, 'height': height}[name]
            if not value:
                errors[name] = self.env._("Enter this measure.")
            elif float_compare(value, low, precision_digits=3) < 0 or float_compare(value, high, precision_digits=3) > 0:
                errors[name] = template._mtm_get_range_error(low, high)
        if not errors and template.mtm_pricing == 'table' and template._mtm_get_table_price(width, height) is None:
            errors['size'] = self.env._("This combination of measures is not available.")
        return errors

    def _mtm_get_errors(self, width, height, extras):
        """Reasons why this size cannot be ordered with these extras, with one more possible key: `extras`."""
        errors = self._mtm_get_size_errors(width, height)
        extras = extras.sudo()
        if extras.product_tmpl_id - self:
            errors['extras'] = self.env._("Some of the chosen extras do not belong to this product.")
        for choice in self._mtm_get_extras().choice_id:
            chosen = extras.filtered(lambda extra: extra.choice_id == choice)
            if len(chosen) != 1:
                errors['extras'] = self.env._("Choose one option: %s.", choice.name)
        return errors

    # -- Prices --------------------------------------------------------------------------------------------------------

    def _mtm_get_table_price(self, width, height):
        """Price of the first step that covers each measure, or None if there is no price for this size."""
        widths, heights, prices = self._mtm_get_table()

        def get_step(steps, value):
            return next((
                index for index, step in enumerate(steps) if float_compare(step, value, precision_digits=3) >= 0
            ), None)

        column, row = get_step(widths, width), get_step(heights, height)
        return prices[row][column] or None if column is not None and row is not None else None

    def _mtm_get_price(self, width, height, extras, rate=None):
        """Price of one piece, in the currency and the unit of measure of the product.

        :param float rate: price per metre that replaces the one of the product, from a pricelist with a fixed price
        :return: dict with `size` (price of the size), `extras` (amount of each extra), `total` and `label`,
            or None if the table has no price for this size
        """
        self.ensure_one()
        template = self.sudo()
        extras = extras.sudo()
        factor = UNITS[template.mtm_uom][0]
        if template.mtm_pricing == 'table':
            size = template._mtm_get_table_price(width, height)
            if size is None:
                return None
            size *= 1 + template.mtm_markup / 100
            width, height = width * factor, height * factor
            area = width * height
            label = self.env._("Price of the size")
        else:
            step = template.mtm_billing_step
            if step:
                width, height = (
                    float_round(value, precision_rounding=step, rounding_method='UP') for value in (width, height)
                )
            width, height = width * factor, height * factor
            is_area = template.mtm_pricing == 'area'
            area = max(width * height, template.mtm_min_billable) if is_area else 0.0
            billed = area if is_area else max(width, template.mtm_min_billable)
            if rate is None:
                rate = template.mtm_rate * (1 + template.mtm_markup / 100)
            size = rate * billed
            label = self.env._(
                "%(quantity)s %(unit)s × %(price)s",
                quantity=self._mtm_format(billed, digits=4), unit="m²" if is_area else "m",
                price=format_amount(self.env, rate, template.currency_id),
            )
        amounts = {extra.id: extra._mtm_get_amount(size, width, height, area) for extra in extras}
        total = max(size + sum(amounts.values()), 0.0)
        if template.mtm_price_rounding:
            total = float_round(total, precision_rounding=template.mtm_price_rounding)
        return {'size': size, 'extras': amounts, 'total': total, 'label': label}

    def _mtm_get_cheapest(self):
        """Measures and extras with the lowest price."""
        self.ensure_one()
        template = self.sudo()
        width, height = template.mtm_min_width, template.mtm_min_height
        if template.mtm_pricing == 'table':
            widths, heights, prices = template._mtm_get_table()
            limits = template._mtm_get_limits()
            precision = 10 ** -UNITS[template.mtm_uom][1]

            def get_smallest_measures(steps, low, high):
                """Smallest measure that can be ordered in each step of the table."""
                previous = 0.0
                for index, step in enumerate(steps):
                    smallest = max(low, previous + precision) if previous else low or step
                    if smallest <= min(step, high):
                        yield index, smallest
                    previous = step

            _price, width, height = min((
                (prices[row][column], smallest_width, smallest_height)
                for row, smallest_height in get_smallest_measures(heights, *limits['height'])
                for column, smallest_width in get_smallest_measures(widths, *limits['width'])
                if prices[row][column]
            ), default=(0.0, widths[0], heights[0]))
        extras = self.env['myndaris.mtm.extra'].sudo()
        for options in template._mtm_get_extras().filtered('choice_id').grouped('choice_id').values():
            price = template._mtm_get_price(width, height, options)
            extras |= min(options, key=lambda extra: price['extras'][extra.id]) if price else options[:1]
        return width, height, extras

    def _mtm_get_price_context(self, width, height, extras):
        """Context that makes the price methods of the product return the price of this size."""
        self.ensure_one()
        return {'mtm_size': (self.id, width, height, tuple(extras.ids))}

    def _mtm_get_price_difference(self, uom=None, currency=None, company=None, date=False):
        """What has to be added to the sales price to get the price of the size in the context."""
        self.ensure_one()
        if not self.mtm_enabled:
            return 0.0
        template_id, *size = self.env.context.get('mtm_size') or (False,)
        rate = self.env.context.get('mtm_rate')
        if template_id == self.id:
            width, height, extra_ids = size
            extras = self.env['myndaris.mtm.extra'].browse(extra_ids)
        elif rate is not None:
            width, height, extras = self._mtm_get_cheapest()
        else:
            return 0.0
        price = self._mtm_get_price(width, height, extras, rate=rate)
        if price is None:
            return 0.0
        difference = price['total'] - self.list_price
        if uom:
            difference = self.uom_id._compute_price(difference, uom)
        if currency:
            difference = self.currency_id._convert(
                difference, currency, company or self.env.company, date or fields.Date.context_today(self), round=False,
            )
        return difference

    def _price_compute(self, price_type, uom=None, currency=None, company=None, date=False):
        prices = super()._price_compute(price_type, uom=uom, currency=currency, company=company, date=date)
        if price_type == 'list_price':
            for template in self:
                prices[template.id] += template._mtm_get_price_difference(uom, currency, company, date)
        return prices

    # -- Form for the measures: quotations and online shop -------------------------------------------------------------

    def _mtm_get_form_values(self):
        """Labels, limits and extras to draw the form where the measures are entered."""
        self.ensure_one()
        template = self.sudo()
        labels = template._mtm_get_labels()
        extras = template._mtm_get_extras()
        measures = [
            {
                'name': name,
                'label': labels[name],
                'min': low,
                'max': high,
                'range': self.env._("%(min)s to %(max)s %(unit)s", **{
                    'min': self._mtm_format(low), 'max': self._mtm_format(high), 'unit': template.mtm_uom,
                }) if low else self.env._("Up to %(max)s %(unit)s", max=self._mtm_format(high), unit=template.mtm_uom),
                'range_error': template._mtm_get_range_error(low, high),
            }
            for name, (low, high) in template._mtm_get_limits().items()
        ]
        default_options = template._mtm_get_default_options(self.env['myndaris.mtm.extra'])
        choices = [
            {
                'id': choice.id,
                'name': choice.name,
                'default': (options & default_options).id,
                'options': [{'id': extra.id, 'name': extra.name} for extra in options],
            }
            for choice, options in extras.filtered('choice_id').grouped('choice_id').items()
        ]
        return {
            'template_id': template.id,
            'name': template.name,
            'unit': template.mtm_uom,
            'measures': measures,
            'start_text': self.env._("Enter the measures to see your price."),
            'missing_error': self.env._("Enter this measure."),
            'choices': choices,
            'extras': [
                {'id': extra.id, 'name': extra.name, 'default': extra.is_default}
                for extra in extras if not extra.choice_id
            ],
        }

    def _mtm_get_description(self, width, height, uom):
        """Measures as text, for example `Width 240 cm × Height 180 cm`."""
        self.ensure_one()
        labels = self._mtm_get_labels()
        parts = [
            "%s %s %s" % (labels[name], self._mtm_format(value), uom)
            for name, value in (('width', width), ('height', height)) if value
        ]
        return " × ".join(parts)

    # -- Online shop ---------------------------------------------------------------------------------------------------

    def _website_show_quick_add(self, product=None):
        """The measures are entered on the page of the product, not from the lists."""
        return not self.mtm_enabled and super()._website_show_quick_add(product)

    def _mtm_read_shop_values(self, values):
        """Check the measures sent by a visitor.

        :param dict|str values: `template`, `width`, `height`, `extras` and `reference`, also as JSON
        :return: the values for the order line and the reasons why it cannot be ordered, if any
        """
        self.ensure_one()
        if isinstance(values, str):
            try:
                values = json.loads(values[:5000])
            except ValueError:
                values = None
        if not isinstance(values, dict) or values.get('template') != self.id:
            values = {}
        width = self._mtm_round(values.get('width'))
        height = self._mtm_round(values.get('height')) if self.mtm_pricing != 'length' else 0.0
        sent_ids = values.get('extras') if isinstance(values.get('extras'), list) else []
        extras = self._mtm_get_extras().filtered(lambda extra: extra.id in sent_ids)
        # Only plain words, so that nobody can send links in the order e-mails
        reference = values.get('reference') if isinstance(values.get('reference'), str) else ''
        reference = ' '.join(re.sub(r"[^\w\s,()+'ºª-]", ' ', reference[:200]).split())[:MAX_REFERENCE].strip()
        errors = self._mtm_get_errors(width, height, extras)
        if not errors and len(extras) != len(sent_ids):
            errors['extras'] = self.env._("Some of the chosen extras are no longer available. Reload the page.")
        return {
            'mtm_width': width,
            'mtm_height': height,
            'mtm_uom': self.mtm_uom,
            'mtm_extra_ids': extras.ids,
            'mtm_reference': reference,
        }, errors

    def _mtm_get_shop_context(self, values):
        """Context to get the price of the measures sent by a visitor. Empty if they cannot be ordered."""
        line_values, errors = self._mtm_read_shop_values(values)
        return {} if errors else self._mtm_get_price_context(
            line_values['mtm_width'], line_values['mtm_height'],
            self.env['myndaris.mtm.extra'].browse(line_values['mtm_extra_ids']),
        )

    def _mtm_get_extra_labels(self, values, get_price, currency):
        """What each extra adds to the price that the customer sees, as text.

        :param dict values: measures and extras chosen by the customer, as in the order line
        :param function get_price: price of this size in the shop with the given extras. The amounts are differences
            between real prices, so they follow the pricelist, the taxes and the rounding.
        """
        self.ensure_one()
        extras = self._mtm_get_extras()
        chosen = extras.browse(values['mtm_extra_ids'])
        amounts = self._mtm_get_price(values['mtm_width'], values['mtm_height'], extras)['extras']
        prices = {}

        def get_rounded_price(extras):
            key = frozenset(extras.ids)
            if key not in prices:
                prices[key] = currency.round(get_price(extras))
            return prices[key]

        labels = {}
        for extra in extras.filtered(lambda extra: amounts[extra.id]):
            others = chosen.filtered(
                lambda other: other != extra and (not extra.choice_id or other.choice_id != extra.choice_id)
            )
            amount = currency.round(get_rounded_price(others + extra) - get_rounded_price(others))
            if amount:
                labels[extra.id] = "%s %s" % ("+" if amount > 0 else "-", format_amount(self.env, abs(amount), currency))
        return labels
