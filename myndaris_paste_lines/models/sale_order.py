from odoo import _, api, fields, models

from ..tools import paste_table


class SaleOrder(models.Model):
    _name: str = 'sale.order'
    _inherit = ['sale.order', 'myndaris.paste.lines.mixin']

    @api.depends('state', 'locked')
    @api.depends_context('uid')
    def _compute_myndaris_paste_allowed(self):
        can_create = self.env['sale.order.line'].has_access('create')
        for order in self:
            order.myndaris_paste_allowed = can_create and order.state in ('draft', 'sent') and not order.locked

    def _myndaris_paste_settings(self):
        return {
            'document': 'sale',
            'line_model': 'sale.order.line',
            'quantity': 'product_uom_qty',
            'unit': 'product_uom',
            'unit_precision': 'Product Unit of Measure',
            'packaging_ok': 'sales',
            'product_ok': 'sale_ok',
            'not_ok_message': _("%s is not for sale."),
            'search_context': {},
        }

    def _myndaris_paste_new_line(self, virtual_order, product):
        return self.env['sale.order.line'].new({'order_id': virtual_order, 'product_id': product.id})

    def _myndaris_paste_line_values(self, result):
        line = result['line']
        values = {
            'product_id': result['product'].id,
            'product_uom_qty': line.product_uom_qty,
            'product_uom': line.product_uom.id,
            'product_packaging_id': line.product_packaging_id.id,
        }
        if result['price'] is not None or result['discount'] is not None:
            # With the price of Odoo next to it, the line keeps the pasted one as if it had been typed
            values.update(price_unit=line.price_unit, technical_price_unit=result['odoo_price'], discount=line.discount)
        if result['row']['description']:
            values['name'] = '\n'.join(filter(None, (line.name, result['row']['description'])))
        return values

    def _myndaris_paste_line_text(self, line):
        return line.with_context(lang=self._get_lang())._get_sale_order_line_multiline_description_sale() or ''

    def _myndaris_paste_has_discounts(self):
        return self.env['product.pricelist.item']._is_discount_feature_enabled()

    def _myndaris_paste_product_notice(self, product):
        if product.sale_line_warn != 'no-message' and self.env.user.has_group('sale.group_warning_sale'):
            return 'problem' if product.sale_line_warn == 'block' else 'warning', product.sale_line_warn_msg
        return super()._myndaris_paste_product_notice(product)

    def _myndaris_paste_product_values(self, row, decimal):
        values = super()._myndaris_paste_product_values(row, decimal)
        price = paste_table.parse_number(row['price'], decimal)[0]
        if price and price > 0:
            company = self.company_id
            values['list_price'] = self.currency_id._convert(price, company.currency_id, company, self.date_order or fields.Date.context_today(self))
        return values


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    myndaris_paste_number = fields.Integer(string="Paste Number", copy=False, readonly=True, help="The lines added in the same paste have the same number.")
