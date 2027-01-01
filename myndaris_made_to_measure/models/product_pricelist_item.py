from odoo import models


class ProductPricelistItem(models.Model):
    _inherit = 'product.pricelist.item'

    def _compute_price(self, product, quantity, uom, date, currency=None, **kwargs):
        """In the made-to-measure products a fixed price is the price per metre, and the rules based on the cost are
        ignored: the cost does not depend on the measures."""
        if not product.mtm_enabled:
            return super()._compute_price(product, quantity, uom, date, currency=currency, **kwargs)
        if self.compute_price == 'fixed':
            currency = currency or self.currency_id
            if product.mtm_pricing != 'table':
                rate = self.currency_id._convert(
                    self.fixed_price, product.currency_id, self.env.company, date, round=False,
                )
                product = product.with_context(mtm_rate=rate)
        elif self.compute_price != 'formula' or self.base != 'standard_price':
            return super()._compute_price(product, quantity, uom, date, currency=currency, **kwargs)
        return self.browse()._compute_price(product, quantity, uom, date, currency=currency or self.currency_id, **kwargs)
