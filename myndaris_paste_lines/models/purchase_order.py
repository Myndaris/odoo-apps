from collections import defaultdict

from odoo import _, api, fields, models

from ..tools.paste_table import clean

LINE_FIELDS = ('name', 'price_unit', 'product_qty', 'product_uom_id', 'tax_ids', 'date_planned', 'discount')


class PurchaseOrder(models.Model):
    _name: str = 'purchase.order'
    _inherit = ['purchase.order', 'myndaris.paste.lines.mixin']

    @api.depends('state', 'locked')
    @api.depends_context('uid')
    def _compute_myndaris_paste_allowed(self):
        can_create = self.env['purchase.order.line'].has_access('create')
        for order in self:
            order.myndaris_paste_allowed = can_create and order.state in ('draft', 'sent') and not order.locked

    def _myndaris_paste_settings(self):
        return {
            'document': 'purchase',
            'line_model': 'purchase.order.line',
            'quantity': 'product_qty',
            'unit': 'product_uom_id',
            'unit_precision': 'Product Unit',
            'product_ok': 'purchase_ok',
            'not_ok_message': _("%s is not for purchase."),
            'search_context': {'partner_id': self.partner_id.id},
        }

    def _myndaris_paste_new_line(self, virtual_order, product):
        line = self.env['purchase.order.line'].new({'order_id': virtual_order, 'product_id': product.id})
        line.onchange_product_id()
        return line

    def _myndaris_paste_line_values(self, result):
        line, row = result['line'], result['row']
        values = {'product_id': result['product'].id}
        values.update({name: line._fields[name].convert_to_write(line[name], line) for name in LINE_FIELDS})
        # With the price of Odoo next to it, the line keeps the pasted one as if it had been typed
        values['technical_price_unit'] = result['odoo_price']
        if row['description']:
            values['name'] = '\n'.join(filter(None, (line.name, row['description'])))
        return values

    def _myndaris_paste_line_text(self, line):
        product = line.product_id.with_context(
            lang=self.partner_id.lang or self.env.lang, seller_id=line.selected_seller_id.id, partner_id=None, company_id=self.company_id.id)
        return line._get_product_purchase_description(product) or ''

    def _myndaris_paste_vendor_products(self, texts):
        found = defaultdict(lambda: self.env['product.product'])
        Product = self.env['product.product'].with_context(active_test=False)
        vendors = self.partner_id | self.partner_id.commercial_partner_id
        domain = [('partner_id', 'in', vendors.ids), ('company_id', 'in', (False, self.company_id.id))]
        for info in self._myndaris_paste_search_codes(self.env['product.supplierinfo'], 'product_code', texts, domain):
            products = info.product_id or info.product_tmpl_id.with_context(active_test=False).product_variant_ids
            found[clean(info.product_code).lower()] |= Product.browse(products.ids)
        return dict(found)

    def _myndaris_paste_product_notice(self, product):
        if product.purchase_line_warn_msg and self.env.user.has_group('purchase.group_warning_purchase'):
            return 'warning', product.purchase_line_warn_msg
        return super()._myndaris_paste_product_notice(product)


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    myndaris_paste_number = fields.Integer(string="Paste Number", copy=False, readonly=True, help="The lines added in the same paste have the same number.")
