from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import format_amount, format_date

from .price_history import TOLERANCE

# Reduced prices converted with currency rates may move this much from one day to the next.
EXCHANGE_TOLERANCE = 0.02


def subtract_entries(periods, entries):
    """Return the parts of some periods in which none of the prices of the history was applied.

    :param periods: list of (start, end)
    """
    for entry in entries:
        periods = [
            (start, end) for period_start, period_end in periods
            for start, end in (
                (period_start, min(period_end, entry.date_start)),
                (max(period_start, entry.date_end or period_end), period_end),
            ) if start < end
        ]
    return periods


class Website(models.Model):
    _inherit = 'website'

    myndaris_lowest_price_enabled = fields.Boolean(
        string="Show the Lowest Price", default=True)
    myndaris_lowest_price_in_shop = fields.Boolean(
        string="Show It in Product Lists", default=True)
    myndaris_lowest_price_days = fields.Integer(string="Lowest Price Period (Days)", default=30)
    myndaris_lowest_price_text = fields.Char(string="Lowest Price Text", translate=True)
    myndaris_lowest_price_progressive = fields.Boolean(string="Progressive Reductions")
    myndaris_price_history_start = fields.Datetime(
        string="Price History Start", readonly=True, copy=False)

    @api.constrains('myndaris_lowest_price_days')
    def _check_myndaris_lowest_price_days(self):
        for website in self:
            if not 30 <= website.myndaris_lowest_price_days <= 365:
                raise ValidationError(self.env._(
                    "The lowest price period must be between 30 and 365 days."))

    @api.constrains('myndaris_lowest_price_text')
    def _check_myndaris_lowest_price_text(self):
        for website in self:
            text = website.myndaris_lowest_price_text
            if text and '{price}' not in text:
                raise ValidationError(self.env._(
                    "The lowest price text must contain {price}, which is replaced with the price."))

    @api.model_create_multi
    def create(self, vals_list):
        websites = super().create(vals_list)
        self.env['myndaris.price.history']._schedule_recording()
        return websites

    # === CURRENT PRICES === #

    def _myndaris_with_shop_env(self):
        """Return the website in a neutral environment, the same for recording and displaying.

        sudo: visitors cannot read all the data the prices are computed from (e.g. taxes or costs).
        """
        self.ensure_one()
        company = self.sudo().company_id
        return self.with_env(self.env(su=True, context={
            'allowed_company_ids': company.ids,
            'website_id': self.id,
        }))

    def _myndaris_filter_sold_products(self, products):
        """Return the variants that are for sale on this website or, if templates are given, those
        that are for sale and create their variants on demand."""
        website = self._myndaris_with_shop_env()
        Product = website.env[products._name]
        sold_products = Product.search([
            ('id', 'in', products.ids),
            ('sale_ok', '=', True),
            ('is_published', '=', True),
            ('website_id', 'in', [False, website.id]),
            *Product._check_company_domain(website.company_id),
        ])
        if Product._name == 'product.template':
            return sold_products.filtered(lambda template: template.has_dynamic_attributes())
        return sold_products

    def _myndaris_get_recorded_pricelists(self):
        """Return a list with the pricelists of the website (an empty one if it uses none)."""
        website = self._myndaris_with_shop_env()
        Pricelist = website.env['product.pricelist']
        if not website.env['res.groups']._is_feature_enabled('product.group_product_pricelist'):
            return [Pricelist]  # the shop ignores the pricelists while the setting is off
        pricelists = Pricelist.search(Pricelist._get_website_pricelists_domain(website))
        return list(pricelists) or [Pricelist]

    def _myndaris_get_public_pricelists(self, pricelists):
        """Return the pricelists whose prices any visitor can get: those that can be chosen in the
        shop, and the one of the visitors who have not chosen any.

        The others may be confidential (e.g. for wholesalers).

        :param pricelists: list of all the pricelists of the website, in their order
        """
        website = self._myndaris_with_shop_env()
        default = website.user_id.partner_id.specific_property_product_pricelist
        if default not in pricelists:
            default = next(
                (pricelist for pricelist in pricelists if not pricelist.country_group_ids),
                pricelists[0])
        return [
            pricelist for pricelist in pricelists if pricelist.selectable or pricelist == default]

    def _myndaris_get_price_infos(self, products, pricelist):
        """Compute the current price of one unit of each product, and whether the shop announces
        it as a reduction.

        This follows `product.template._get_additional_combination_info` of `website_sale`. The
        shop shows the price of the main unit of the product on the website, which may be a
        packaging: the returned price is converted to the unit of the product.

        :param products: variants, or templates (without the extra prices of their attributes)
        :return: {product_id: {currency, price, discount, is_reduced, hidden}}
        """
        website = self._myndaris_with_shop_env()
        products = products.with_env(website.env)
        pricelist = pricelist.with_env(website.env)
        company = website.company_id
        currency = pricelist.currency_id or company.currency_id
        PricelistItem = website.env['product.pricelist.item']
        has_comparison = website.env['res.groups']._is_feature_enabled(
            'website_sale.group_product_price_comparison')
        # Do not use `website.tax_display`: it depends on the pricelist of the current request.
        tax_display = (
            'total_excluded'
            if (pricelist.tax_display or website.show_line_subtotals_tax_selection) == 'tax_excluded'
            else 'total_included'
        )

        result = {}
        for product_id, (price, rule_id) in pricelist._compute_price_rule(products, 1.0).items():
            product = products.browse(product_id)
            main_uom = product._get_main_uom()
            rule = PricelistItem.browse(rule_id)
            discount = 0.0
            is_reduced = False
            if rule._show_discount_on_shop():
                base_price = rule._compute_price_before_discount(
                    product=product, quantity=1.0, uom=main_uom, currency=currency)
                if currency.compare_amounts(base_price, price) > 0:
                    is_reduced = True
                    # A rule with an extra fee can make a price of zero negative.
                    if base_price > 0:
                        discount = (1 - price / base_price) * 100
            if not is_reduced and has_comparison and product.compare_list_price:
                compare_price = product.currency_id._convert(
                    product.compare_list_price, currency, company, round=False)
                taxes = product.taxes_id._filter_taxes_by_company(company)
                shown_price = price
                if taxes:
                    shown_price = product._apply_taxes_to_price(
                        price, currency, product_taxes=taxes, taxes=taxes, tax_display=tax_display)
                is_reduced = currency.compare_amounts(compare_price, shown_price) > 0
            result[product_id] = {
                'currency': currency,
                'price': main_uom._compute_price(price, product.uom_id),
                'discount': discount,
                'is_reduced': is_reduced,
                'hidden': (
                    currency.is_zero(price) and website._prevent_product_sale(product, True)),
            }
        return result

    # === PRIOR PRICES === #

    def _myndaris_get_prior_prices(self, products, pricelist, periods=None):
        """Return the lowest price applied in the days before the current reduction.

        Products without a reduction, or without any price recorded before it, are left out.

        :param products: variants, or templates with variants created on demand
        :param periods: {product_id: [(start, end)]}, to use the prices of these periods instead,
            whether the products have a reduction or not
        :return: {product_id: {price, discount, since, missing_periods}}, where `since` is the
            start of the history when it does not cover the whole period yet, and
            `missing_periods` are the parts of the period without any price of the product
        """
        self.ensure_one()
        # sudo: visitors have no access to the history; they only get the resulting price.
        website = self.sudo()
        currency = pricelist.sudo().currency_id or website.company_id.currency_id
        own_entries = None
        if periods is None:
            price_infos = {
                product_id: price_info for product_id, price_info
                in website._myndaris_get_price_infos(products, pricelist).items()
                if price_info['is_reduced']
            }
            if not price_infos:
                return {}
            starts, own_entries = website._myndaris_get_reductions(
                products, price_infos, pricelist, currency)
            length = timedelta(days=website.myndaris_lowest_price_days)
            periods = {
                product_id: [(start - length, start)] for product_id, start in starts.items()}

        lowest_entries, missing_periods = website._myndaris_get_lowest_entries(
            products, pricelist, currency, periods, own_entries)
        history_start = website.myndaris_price_history_start
        return {
            product_id: {
                'price': lowest.price,
                'discount': lowest.discount,
                'since': (
                    history_start if history_start and history_start > periods[product_id][0][0]
                    else False),
                'missing_periods': missing_periods[product_id],
            } for product_id, lowest in lowest_entries.items()
        }

    def _myndaris_get_lowest_entries(
        self, products, pricelist, currency, periods, own_entries=None
    ):
        """Return the line of the history with the lowest price applied in the given periods.

        The pricelist may have no prices in a part of them, e.g. if it was created for the sale or
        a few days before it: that part uses the prices of the first public pricelist that has
        them. The prices of the other pricelists must not be disclosed.

        :param periods: {product_id: [(start, end)]}
        :param own_entries: {product_id: lines of the pricelist}, if they have been read already
        :return: ({product_id: line}, {product_id: parts of the periods without any price})
        """
        self.ensure_one()
        missing_periods = dict(periods)
        used_entries = {}

        def read_history(domain):
            all_periods = [
                period for missing in missing_periods.values() for period in missing]
            return self._myndaris_read_history(
                products.browse(
                    [product_id for product_id, missing in missing_periods.items() if missing]),
                currency, min(start for start, _end in all_periods), [
                    ('date_start', '<', max(end for _start, end in all_periods)),
                    *domain,
                ])

        def use_entries(product_id, entries):
            entries = [
                entry for entry in entries
                if any(
                    entry.date_start < end and (not entry.date_end or entry.date_end > start)
                    for start, end in missing_periods[product_id])
            ]
            used_entries.setdefault(product_id, []).extend(entries)
            missing_periods[product_id] = subtract_entries(missing_periods[product_id], entries)

        if own_entries is None:
            own_entries = read_history([('pricelist_id', '=', pricelist.id)])
        for product_id in periods:
            use_entries(product_id, own_entries.get(product_id, []))
        if any(missing_periods.values()):
            public_entries = read_history([
                ('pricelist_id', '!=', pricelist.id),
                ('is_public', '=', True),
            ])
            for product_id, entries in public_entries.items():
                for public_pricelist in self._myndaris_sort_pricelists(entries):
                    use_entries(product_id, [
                        entry for entry in entries if entry.pricelist_id == public_pricelist])

        lowest_entries = {
            product_id: min(entries, key=lambda entry: entry.price)
            for product_id, entries in used_entries.items() if entries
        }
        return lowest_entries, missing_periods

    def _myndaris_get_reductions(self, products, price_infos, pricelist, currency):
        """Return when the reductions announced now were first applied, and the prices of the
        pricelist since the period before them.

        The history may have a line per day, when the prices are converted with currency rates.
        Read the last ones first, and go further back only for the reductions that last longer.

        :return: ({product_id: start}, {product_id: lines of the history, the newest first})
        """
        self.ensure_one()
        now = self.env['myndaris.price.history']._get_now()
        period = timedelta(days=self.myndaris_lowest_price_days)
        starts = dict.fromkeys(price_infos, now)
        entries_by_product = {}
        pending_ids = list(price_infos)
        span = 3 * period
        while pending_ids:
            since = min(starts[product_id] for product_id in pending_ids) - span
            entries = self._myndaris_read_history(
                products.browse(pending_ids), currency, since,
                [('pricelist_id', '=', pricelist.id)])
            entries_by_product.update(entries)
            for product_id in pending_ids:
                starts[product_id] = self._myndaris_get_reduction_start(
                    entries.get(product_id, []), price_infos[product_id], now)
            # A start is certain once the whole period before it has been read.
            pending_ids = [
                product_id for product_id in pending_ids if starts[product_id] - period < since]
            span *= 2
        return starts, entries_by_product

    def _myndaris_read_history(self, products, currency, since, domain):
        """Return the prices of some variants or templates that were still applied after a date.

        :return: {product_id: lines of the history, the newest first}
        """
        self.ensure_one()
        History = self.env['myndaris.price.history']
        return History.search([
            ('website_id', '=', self.id),
            *History._get_products_domain(products),
            ('currency_id', '=', currency.id),
            '|', ('date_end', '=', False), ('date_end', '>', since),
            *domain,
        ]).grouped(lambda entry: entry._get_product().id)

    @api.model
    def _myndaris_sort_pricelists(self, entries):
        """Return the pricelists of the entries in the order in which the shop uses them."""
        pricelists = {entry.pricelist_id.id: entry.pricelist_id for entry in entries}.values()
        return sorted(pricelists, key=lambda pricelist: (
            not pricelist, pricelist.sequence, pricelist.id or 0))

    def _myndaris_get_reduction_start(self, entries, price_info, now):
        """Return when the reduction that is announced now was first applied.

        By default, every change of the reduced price is a new reduction. With the option for
        progressive reductions, further price cuts without interruption belong to the first one.

        :param entries: lines of one product and pricelist, the newest first
        """
        self.ensure_one()
        currency = price_info['currency']
        start = now
        next_price = price_info['price']
        for entry in entries:
            entry_end = entry.date_end or now
            if entry_end < start - TOLERANCE:
                break
            same_price = currency.compare_amounts(entry.price, next_price) == 0
            if not entry.is_reduced:
                # The price was lowered shortly before the crossed-out price was added.
                if not (same_price and entry_end - entry.date_start <= TOLERANCE):
                    break
            elif not (
                same_price
                or (
                    currency != entry.product_tmpl_id.currency_id
                    and abs(entry.price - next_price) <= EXCHANGE_TOLERANCE * abs(next_price)
                )
                or (self.myndaris_lowest_price_progressive and entry.price > next_price)
            ):
                break
            start = min(start, entry.date_start)
            next_price = entry.price
        return start

    def _myndaris_format_lowest_price(self, amount, currency, since=False):
        """Return the plain text for the customers, in the language of the environment."""
        self.ensure_one()
        price = format_amount(self.env, amount, currency)
        if since:
            text = self.env._("Lowest price recorded since {date}: {price}")
            return text.replace('{date}', format_date(self.env, since)).replace('{price}', price)
        text = self.myndaris_lowest_price_text or self.env._(
            "Lowest price in the {days} days before the reduction: {price}")
        return text.replace('{days}', str(self.myndaris_lowest_price_days)).replace('{price}', price)
