from odoo import models
from odoo.http import request

# Fields that change the online price of a product, or whether it is for sale online.
PRICE_FIELDS = {
    'active', 'categ_id', 'company_id', 'compare_list_price', 'is_published', 'list_price',
    'sale_ok', 'taxes_id', 'uom_id', 'website_id',
}


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    def write(self, vals):
        res = super().write(vals)
        if not PRICE_FIELDS.isdisjoint(vals):
            self._myndaris_record_prices()
        return res

    def _create_variant_ids(self):
        res = super()._create_variant_ids()
        # Products whose variants are created on demand have a price before they have any variant.
        self.env['myndaris.price.history']._record_changes(self)
        return res

    def _myndaris_record_prices(self):
        # sudo: all the variants are needed, whatever the access rules of the user.
        variants = self.env['product.product'].sudo().with_context(active_test=False).search([
            ('product_tmpl_id', 'in', self.ids),
        ])
        self.env['myndaris.price.history']._record_changes(variants)
        self.env['myndaris.price.history']._record_changes(self)

    def _get_additionnal_combination_info(self, product_or_template, quantity, uom, date, website):
        """Add the lowest price before the reduction, as a text ready to be shown."""
        info = super()._get_additionnal_combination_info(
            product_or_template, quantity, uom, date, website)
        info['myndaris_lowest_price'] = False

        compare_list_price = info.get('compare_list_price')
        is_reduced = info['has_discounted_price'] or (
            compare_list_price and compare_list_price > info['price'])
        if not is_reduced or not website.myndaris_lowest_price_enabled:
            return info

        # The prices before the reduction, each with the extra price to add to it.
        priors = []
        missing_periods = None
        if product_or_template.is_product_variant:
            template = product_or_template.product_tmpl_id
            prior = website._myndaris_get_prior_prices(
                product_or_template, request.pricelist).get(product_or_template.id)
            if prior:
                # Attributes that do not create variants have no history: add their current extra
                # price.
                priors.append((prior, product_or_template.env.context.get(
                    'no_variant_attributes_price_extra', 0)))
                missing_periods = {template.id: prior['missing_periods']}
        else:
            template = product_or_template
        if template.has_dynamic_attributes() and (not priors or missing_periods[template.id]):
            # The variant does not exist yet, or was created during the reduction or shortly before
            # it: for the time without variant, use the price of the product and add the current
            # extra prices of all the attributes.
            prior = website._myndaris_get_prior_prices(
                template, request.pricelist, periods=missing_periods).get(template.id)
            if prior:
                priors.append((prior, product_or_template._get_attributes_extra_price()))
        if not priors:
            return info

        currency = info['currency']
        prices = []
        for prior, extra_price in priors:
            extra_price = product_or_template.currency_id._convert(
                extra_price,
                currency,
                self.env.company,
                date,
                round=False,
            )
            prices.append(prior['price'] + extra_price * (1 - prior['discount'] / 100))
        price = min(prices)
        # The history keeps the price of one unit of the product, but the customer may choose
        # another unit or a packaging.
        price = product_or_template.uom_id._compute_price(price, uom)
        if info['product_taxes']:
            price = self._apply_taxes_to_price(
                price, currency, info['product_taxes'], info['taxes'], product_or_template,
                website=website)
        info['myndaris_lowest_price'] = website._myndaris_format_lowest_price(
            price, currency, priors[0][0]['since'])
        return info

    def _get_sales_prices(self, website):
        """Add the lowest price before the reduction to the products of the shop page."""
        res = super()._get_sales_prices(website)
        if not (website.myndaris_lowest_price_enabled and website.myndaris_lowest_price_in_shop):
            return res

        # The shop shows no price and no reduction when it hides the prices of zero.
        hide_zero = website.prevent_zero_price_sale
        templates = self.filtered(lambda template: (
            res[template.id].get('base_price', 0) > res[template.id]['price_reduce']
            and (res[template.id]['price_reduce'] or not hide_zero)
        ))
        for template_id, text in templates._myndaris_get_lowest_price_texts(website).items():
            res[template_id]['myndaris_lowest_price'] = text
        return res

    def _myndaris_get_lowest_price_texts(self, website):
        """Return the texts of the products that are shown with one price for all their variants:
        use the lowest one of the variants.

        :return: {template_id: text}, without the products that have no price before the reduction
        """
        if not self:
            return {}

        currency = website.currency_id
        prior_prices = website._myndaris_get_prior_prices(
            self.product_variant_ids, request.pricelist)
        dynamic_templates = self.filtered(lambda template: template.has_dynamic_attributes())
        base_prices = (
            website._myndaris_get_prior_prices(dynamic_templates, request.pricelist)
            if dynamic_templates else {})
        texts = {}
        for template in self:
            template_prices = [
                prior_prices[variant.id] for variant in template.product_variant_ids
                if variant.id in prior_prices
            ]
            if template.id in base_prices:
                template_prices.append(base_prices[template.id])
            if not template_prices:
                continue
            prior = min(template_prices, key=lambda values: values['price'])
            product_taxes = template.sudo().taxes_id._filter_taxes_by_company(self.env.company)
            price = self._apply_taxes_to_price(
                prior['price'], currency, product_taxes,
                request.fiscal_position.map_tax(product_taxes), template, website=website)
            texts[template.id] = website._myndaris_format_lowest_price(
                price, currency, prior['since'])
        return texts
