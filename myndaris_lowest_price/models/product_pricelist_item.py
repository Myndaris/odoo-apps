from datetime import timedelta

from odoo import api, fields, models


class ProductPricelistItem(models.Model):
    _inherit = 'product.pricelist.item'

    @api.model_create_multi
    def create(self, vals_list):
        items = super().create(vals_list)
        items._myndaris_record_prices(items._myndaris_get_affected_products())
        items._myndaris_schedule_dates()
        return items

    def write(self, values):
        old_products = self._myndaris_get_affected_products()
        res = super().write(values)
        new_products = self._myndaris_get_affected_products()
        if old_products is None or new_products is None:
            self._myndaris_record_prices(None)
        else:
            self._myndaris_record_prices([
                old | new for old, new in zip(old_products, new_products)])
        if 'date_start' in values or 'date_end' in values:
            self._myndaris_schedule_dates()
        return res

    def unlink(self):
        products = self._myndaris_get_affected_products()
        res = super().unlink()
        self._myndaris_record_prices(products)
        return res

    def _myndaris_get_affected_products(self):
        """Return the variants and the templates of the rules, or None if there are rules for many
        products."""
        if any(item.applied_on in ('2_product_category', '3_global') for item in self):
            return None
        # sudo: all the variants are needed, whatever the access rules of the user.
        items = self.sudo()
        templates = items.filtered(lambda item: item.applied_on == '1_product').product_tmpl_id
        variants = items.product_id | self.env['product.product'].sudo().search([
            ('product_tmpl_id', 'in', templates.ids),
        ])
        return variants, templates

    @api.model
    def _myndaris_record_prices(self, products):
        history = self.env['myndaris.price.history']
        if products is None:
            history._schedule_recording()
        else:
            for records in products:
                history._record_changes(records)

    def _myndaris_schedule_dates(self):
        """Record the prices when the rules start and end."""
        now = fields.Datetime.now()
        moments = set()
        for item in self:
            if item.date_start and item.date_start > now:
                moments.add(item.date_start)
            if item.date_end and item.date_end > now:
                # The rule still applies at its end date.
                moments.add(item.date_end + timedelta(minutes=1))
        if moments:
            self.env['myndaris.price.history']._schedule_recording(at=sorted(moments))
