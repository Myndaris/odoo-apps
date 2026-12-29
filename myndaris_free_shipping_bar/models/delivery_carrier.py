from odoo import api, fields, models
from odoo.tools import float_round

# "Free if order amount is above" has no effect on methods based on rules
# (see `rate_shipment` in `delivery`), and picking up the order in a store is not shipping.
IGNORED_DELIVERY_TYPES = ('base_on_rule', 'in_store')


class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'

    @api.model
    def _myndaris_fsb_threshold_domain(self):
        """Return the domain of the methods that become free from an amount."""
        return [
            ('free_over', '=', True),
            ('amount', '>', 0),
            ('delivery_type', 'not in', IGNORED_DELIVERY_TYPES),
        ]

    def _myndaris_fsb_is_always_free(self, order):
        """Whether a fixed price method costs nothing for this order, whatever its amount."""
        self.ensure_one()
        return self.delivery_type == 'fixed' and order.currency_id.is_zero(
            order.pricelist_id._get_product_price(self.product_id, 1.0))

    def _myndaris_fsb_is_address_dependent(self):
        self.ensure_one()
        return bool(self.country_ids or self.state_ids or self.zip_prefix_ids)

    def _myndaris_fsb_match_without_address(self, order, country):
        """Whether the method may be available when only the country is known, or not even that."""
        self.ensure_one()
        return (
            (not self.country_ids or country in self.country_ids)
            and self._match_must_have_tags(order)
            and self._match_excluded_tags(order)
            and self._match_weight(order)
            and self._match_volume(order)
        )

    def _myndaris_fsb_get_progress(self, order):
        """Compare the order with the free shipping amount, like `rate_shipment` in `delivery`.

        The compared amount includes taxes and discounts, but not the delivery.

        :return: {reached, missing, percent}, with the missing amount in the currency of the order
        """
        self.ensure_one()
        amount = self._compute_currency(
            order, order._compute_amount_total_without_delivery(), 'pricelist_to_company')
        if amount >= self.amount:
            return {'reached': True, 'missing': 0.0, 'percent': 100}
        company_currency, order_currency = self._get_conversion_currencies(
            order, 'company_to_pricelist')
        missing = company_currency._convert(
            self.amount - amount, order_currency, order.company_id,
            order.date_order or fields.Date.today(), round=False)
        return {
            'reached': False,
            # Rounded up: adding exactly the amount that is shown must be enough. The first rounding
            # removes the noise of the subtraction, that would add another cent.
            'missing': float_round(
                float_round(missing, precision_digits=6),
                precision_rounding=order_currency.rounding, rounding_method='UP'),
            'percent': max(0, min(99, int(amount / self.amount * 100))),
        }
