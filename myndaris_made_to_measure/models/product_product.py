from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools.misc import format_amount


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _price_compute(self, price_type, uom=None, currency=None, company=None, date=False):
        prices = super()._price_compute(price_type, uom=uom, currency=currency, company=company, date=date)
        if price_type == 'list_price':
            for product in self:
                prices[product.id] += product.product_tmpl_id._mtm_get_price_difference(uom, currency, company, date)
        return prices

    def _website_show_quick_add(self):
        return not self.mtm_enabled and super()._website_show_quick_add()

    def _mtm_check_internal_user(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user._is_internal():
            raise AccessError(self.env._("Only internal users can use the made-to-measure calculator."))

    @api.readonly
    def mtm_get_dialog_data(self):
        """What the measures dialog of the quotations shows for this product."""
        self._mtm_check_internal_user()
        return self.product_tmpl_id._mtm_get_form_values()

    @api.readonly
    def mtm_get_quote(self, width, height, extra_ids, order=None):
        """Price of one piece with its breakdown, for the measures dialog.

        :param dict order: optional data of the quotation line (`company_id`, `pricelist_id`, `currency_id`, `date`,
            `quantity`, `uom_id` and `ptav_ids`) to show also the price for its customer
        """
        self._mtm_check_internal_user()
        order = order or {}
        if order.get('company_id') in self.env.companies.ids:
            self = self.with_company(order['company_id'])
        template = self.product_tmpl_id
        extras = self.env['myndaris.mtm.extra'].browse(extra_ids).exists()
        width, height = template._mtm_round(width), template._mtm_round(height)
        errors = template._mtm_get_errors(width, height, extras)
        if errors:
            return {'errors': errors}

        quote = template._mtm_get_price(width, height, extras)
        currency = template.currency_id
        lines = [{'label': quote['label'], 'amount': format_amount(self.env, quote['size'], currency)}]
        lines += [
            {'label': extra.name, 'amount': format_amount(self.env, quote['extras'][extra.id], currency)}
            for extra in extras if not currency.is_zero(quote['extras'][extra.id])
        ]
        ptavs = self.env['product.template.attribute.value'].browse(order.get('ptav_ids') or [])
        product = self.with_context(**self._get_product_price_context(ptavs))
        list_price = quote['total'] + product._get_attributes_extra_price()
        rest = list_price - quote['size'] - sum(quote['extras'].values())
        if not currency.is_zero(rest):
            has_variant_price = not currency.is_zero(list_price - quote['total'])
            label = self.env._("Product options and rounding") if has_variant_price else self.env._("Rounding")
            lines.append({'label': label, 'amount': format_amount(self.env, rest, currency)})
        result = {'errors': {}, 'lines': lines, 'price': format_amount(self.env, list_price, currency), 'customer_price': ''}

        if order.get('currency_id'):
            order_currency = self.env['res.currency'].browse(order['currency_id'])
            uom = self.env['uom.uom'].browse(order.get('uom_id') or self.uom_id.id)
            price = self.env['product.pricelist'].browse(order.get('pricelist_id') or [])._get_product_price(
                product.with_context(**template._mtm_get_price_context(width, height, extras)),
                order.get('quantity') or 1.0,
                currency=order_currency,
                uom=uom,
                date=order.get('date') and fields.Datetime.to_datetime(order['date']) or fields.Datetime.now(),
            )
            if order_currency != currency or uom != self.uom_id or currency.compare_amounts(price, list_price):
                result['customer_price'] = format_amount(self.env, price, order_currency)
        return result
