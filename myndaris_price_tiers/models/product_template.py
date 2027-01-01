import math
from collections import defaultdict

from odoo import fields, models
from odoo.http import request
from odoo.tools import float_round
from odoo.tools.misc import format_amount, formatLang


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    myndaris_pt_hidden = fields.Boolean(
        string="Hide Quantity Prices",
        help="Do not show the prices by quantity of this product in the online shop. The prices "
             "themselves do not change.")

    def _myndaris_pt_is_shown(self, website):
        """Combos are left out: their price depends on the products that the customer chooses."""
        self.ensure_one()
        return website.myndaris_pt_enabled and not self.myndaris_pt_hidden and self.type != 'combo'

    def _myndaris_pt_get_rules(self, products, pricelist):
        """Return the rules that may set the price of some products now, for any quantity.

        The rules of the pricelists they are based on are included, because the price also changes
        at their quantities.
        """
        now = fields.Datetime.now()
        # sudo: visitors cannot read all the pricelists. Only the quantities are taken from here.
        rules = self.env['product.pricelist.item'].sudo()
        pending = pricelist.sudo()
        done = pending.browse()
        while pending:
            current = pending[0]
            current_rules = current._get_applicable_rules(products, now)
            rules |= current_rules
            done |= current
            pending |= current_rules.filtered(lambda rule: rule.base == 'pricelist').base_pricelist_id
            pending -= done
        return rules

    def _myndaris_pt_get_quantities(self, product_or_template, rules, uom):
        """Return in order the quantities, in the given unit, at which the price may change.

        They are rounded up, because the cart only accepts whole numbers.
        """
        quantities = {1}
        for rule in rules:
            if not rule._is_applicable_for(product_or_template, rule.min_quantity or 1.0):
                continue
            # The quantities of the rules are in the unit of the product.
            quantity = product_or_template.uom_id._compute_quantity(
                rule.min_quantity, uom, round=False, raise_if_failure=False)
            quantities.add(max(1, math.ceil(float_round(quantity, precision_digits=6))))
        return sorted(quantities)

    def _myndaris_pt_get_tiers(self, product_or_template, uom=None, with_total=False):
        """Return the quantities from which the visitor pays less, with the prices of the cart.

        The quantities for which the price goes up are not returned, so there can be gaps between
        the tiers.

        :param product_or_template: the variant, or the template if the variant does not exist yet,
            with the context of `_get_product_price_context`
        :param uom: unit chosen by the visitor
        :param bool with_total: whether to calculate the amount of each minimum quantity
        :return: list of {min, max, price, saving, total}, empty if the price never goes down. The
            last tier can have no maximum
        """
        self.ensure_one()
        website = request.website
        if not self._myndaris_pt_is_shown(website):
            return []

        uom = uom or self.uom_id
        currency = website.currency_id
        rules = self._myndaris_pt_get_rules(product_or_template, request.pricelist)
        ranges = []
        for quantity in self._myndaris_pt_get_quantities(product_or_template, rules, uom):
            info = self._get_additionnal_combination_info(
                product_or_template, quantity, uom, fields.Date.context_today(self), website)
            price = self._myndaris_pt_get_price(product_or_template, quantity, uom, info)
            if ranges and not currency.compare_amounts(price, ranges[-1]['price']):
                continue
            if ranges:
                ranges[-1]['max'] = quantity - 1
            ranges.append({'min': quantity, 'max': None, 'price': price, 'info': info})

        # Without a price there is nothing to compare, and the shop may even hide it.
        if currency.is_zero(ranges[0]['price']):
            return []
        tiers = ranges[:1]
        for price_range in ranges[1:]:
            if (
                not currency.is_zero(price_range['price'])
                and currency.compare_amounts(price_range['price'], tiers[-1]['price']) < 0
            ):
                tiers.append(price_range)
        if len(tiers) == 1:
            return []

        for tier in tiers:
            info = tier.pop('info')
            # Rounded down, so that the saving is never exaggerated. The first rounding removes the
            # noise of the division: 4.999999999999993 is 5.
            saving = float_round(
                (1 - tier['price'] / tiers[0]['price']) * 100, precision_digits=6)
            tier['saving'] = float_round(saving, precision_digits=1, rounding_method='DOWN')
            if with_total:
                tier['total'] = self._myndaris_pt_get_total(
                    product_or_template, tier['min'], uom, info)
        return tiers

    def _myndaris_pt_get_line_price(
        self, price_rule, product_or_template, quantity, uom, currency,
    ):
        """Return the unit price and the discount that the cart writes in a line.

        With some rules, the cart keeps the price before the discount, and a discount with few
        decimals.

        :param tuple price_rule: price of the pricelist and id of the rule that sets it
        """
        price, rule_id = price_rule
        rule = self.env['product.pricelist.item'].sudo().browse(rule_id)
        if rule._show_discount():
            price_before_discount = rule._compute_price_before_discount(
                product=product_or_template, quantity=quantity, uom=uom,
                date=fields.Datetime.now(), currency=currency)
            if price_before_discount > price:
                return price_before_discount, float_round(
                    (1 - price / price_before_discount) * 100,
                    precision_digits=self.env['decimal.precision'].precision_get('Discount'))
        return price, 0.0

    def _myndaris_pt_get_price(self, product_or_template, quantity, uom, info):
        """Return the price of one unit in a cart line with this quantity.

        It is the one of the product page, except if the discount has many decimals: the cart rounds
        it, and the difference can be seen in expensive products.

        :param dict info: result of `_get_additionnal_combination_info` for the same quantity
        """
        if not info['has_discounted_price']:
            return info['price']
        currency = info['currency']
        price, discount = self._myndaris_pt_get_line_price(
            request.pricelist._get_product_price_rule(
                product_or_template, quantity, uom=uom, currency=currency),
            product_or_template, quantity, uom, currency)
        if not discount:
            return info['price']
        price *= 1 - discount / 100
        if not info['product_taxes']:
            return price
        return self._apply_taxes_to_price(
            price, currency, info['product_taxes'], info['taxes'], product_or_template,
            website=request.website)

    def _myndaris_pt_get_total(self, product_or_template, quantity, uom, info):
        """Return the amount of a cart line with this quantity.

        It can differ from the unit price multiplied by the quantity, because the taxes are
        calculated and rounded on the whole line.

        :param dict info: result of `_get_additionnal_combination_info` for the same quantity
        """
        website = request.website
        currency = info['currency']
        price, discount = self._myndaris_pt_get_line_price(
            request.pricelist._get_product_price_rule(
                product_or_template, quantity, uom=uom, currency=currency),
            product_or_template, quantity, uom, currency)

        AccountTax = self.env['account.tax']
        line = AccountTax._prepare_base_line_for_taxes_computation(
            {},
            product_id=product_or_template,
            tax_ids=info['taxes'],
            price_unit=self.env['product.product']._get_tax_included_unit_price_from_price(
                price, info['product_taxes'], product_taxes_after_fp=info['taxes']),
            discount=discount,
            quantity=quantity,
            currency_id=currency,
            partner_id=self.env.user.partner_id,
        )
        AccountTax._add_tax_details_in_base_line(line, self.env.company)
        AccountTax._round_base_lines_tax_details([line], self.env.company)
        if website.show_line_subtotals_tax_selection == 'tax_excluded':
            return line['tax_details']['total_excluded_currency']
        return line['tax_details']['total_included_currency']

    def _myndaris_pt_render(self, combination, product_id, uom_id=None):
        """Return the HTML with the quantity prices of a combination, or an empty text.

        :param combination: chosen `product.template.attribute.value` records
        :param product_id: id of the variant, if it exists
        :param uom_id: id of the chosen unit, if the product is sold in several ones
        """
        self.ensure_one()
        website = request.website
        product = self.env['product.product'].browse(product_id) or self
        product = product.with_context(**product._get_product_price_context(combination))
        uom = self._get_available_uoms().filtered(lambda uom: uom.id == uom_id) or self.uom_id
        tiers = self._myndaris_pt_get_tiers(
            product, uom, with_total=website.myndaris_pt_show_total)
        if not tiers:
            return ''

        for tier in tiers:
            tier.update(self._myndaris_pt_get_labels(tier, website.currency_id))
        return self.env['ir.ui.view']._render_template('myndaris_price_tiers.price_tiers', {
            'website': website,
            'tiers': tiers,
            'uom_name': uom.name if self._has_multiple_uoms() else '',
            # Without the quantity box, the visitor can only buy one unit.
            'selectable': website.is_view_active('website_sale.product_quantity'),
            # A list of quantities alone would say nothing.
            'show_price': website.myndaris_pt_show_price or not (
                website.myndaris_pt_show_saving or website.myndaris_pt_show_total),
            'title': website.myndaris_pt_title or self.env._("Quantity prices"),
            'message': website._myndaris_pt_get_message(tiers, tiers[0]['min']),
            'message_text': website._myndaris_pt_get_message_text(),
        })

    def _myndaris_pt_get_labels(self, tier, currency):
        """Return the texts of a tier in the language of the visitor."""
        minimum = formatLang(self.env, tier['min'], digits=0)
        if tier['max'] is None:
            quantity = f"{minimum}+"
        elif tier['max'] == tier['min']:
            quantity = minimum
        else:
            quantity = f"{minimum} – {formatLang(self.env, tier['max'], digits=0)}"
        saving = tier['saving']
        return {
            'min_label': minimum,
            'quantity_label': quantity,
            'price_label': format_amount(self.env, tier['price'], currency),
            'saving_label': saving and self.env._(
                "%(percentage)s%%",
                percentage=formatLang(self.env, saving, digits=0 if saving.is_integer() else 1)),
            'total_label': 'total' in tier and format_amount(self.env, tier['total'], currency),
        }

    # === SHOP PAGE === #

    def _get_sales_prices(self, website):
        """Add the lowest quantity price to the products of the shop page."""
        res = super()._get_sales_prices(website)
        if website.myndaris_pt_in_shop:
            templates = self.filtered(lambda template: (
                res[template.id]['price_reduce'] and template._myndaris_pt_is_shown(website)))
            for template, price, quantity in templates._myndaris_pt_get_lowest_prices(website):
                if website.currency_id.compare_amounts(price, res[template.id]['price_reduce']) < 0:
                    res[template.id]['myndaris_pt_from'] = website._myndaris_pt_get_from_text(
                        price, quantity)
        return res

    def _myndaris_pt_get_shop_quantities(self, rules, website):
        """Return the quantities of several units with other prices that the stock allows."""
        self.ensure_one()
        quantities = [
            quantity for quantity in self._myndaris_pt_get_quantities(self, rules, self.uom_id)
            if quantity > 1]
        # The stock only limits the sales with Website Stock.
        if (
            quantities
            and 'allow_out_of_stock_order' in self._fields
            and self.is_storable
            and not self.allow_out_of_stock_order
        ):
            # sudo: visitors cannot read the stock.
            available = max((
                website._get_product_available_qty(product)
                for product in self.sudo().product_variant_ids
            ), default=0)
            quantities = [quantity for quantity in quantities if quantity <= available]
        return quantities

    def _myndaris_pt_get_lowest_prices(self, website):
        """Return the lowest price of each product when several units are bought.

        As in the rest of the shop page, the price is the one of the product, not of a variant.

        :return: list of (template, price, minimum quantity)
        """
        pricelist = request.pricelist
        currency = website.currency_id
        rules = self._myndaris_pt_get_rules(self, pricelist) if self else ()
        templates_by_quantity = defaultdict(self.browse)
        for template in self:
            for quantity in template._myndaris_pt_get_shop_quantities(rules, website):
                templates_by_quantity[quantity] |= template

        lowest = {}
        for quantity in sorted(templates_by_quantity):
            templates = templates_by_quantity[quantity]
            prices = pricelist._compute_price_rule(templates, quantity)
            for template in templates:
                price_rule = prices[template.id]
                if not currency.is_zero(price_rule[0]) and (
                    template not in lowest
                    or currency.compare_amounts(price_rule[0], lowest[template][0][0]) < 0
                ):
                    lowest[template] = (price_rule, quantity)

        res = []
        for template, (price_rule, quantity) in lowest.items():
            price, discount = self._myndaris_pt_get_line_price(
                price_rule, template, quantity, template.uom_id, currency)
            price *= 1 - discount / 100
            product_taxes = template.sudo().taxes_id._filter_taxes_by_company(self.env.company)
            taxes = request.fiscal_position.map_tax(product_taxes)
            res.append((template, self._apply_taxes_to_price(
                price, currency, product_taxes, taxes, template, website=website), quantity))
        return res
