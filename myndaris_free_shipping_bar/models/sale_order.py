from odoo import models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _myndaris_get_free_shipping_bar(self):
        """Return what the free shipping bar of the cart has to show, or False to hide it."""
        self.ensure_one()
        website = self.website_id
        if (
            not website.myndaris_fsb_enabled
            or not self._has_deliverable_products()
            or self._myndaris_fsb_has_shipping_reward()
            or self._is_partially_paid()  # Odoo does not let customers change this cart
        ):
            return False
        # `myndaris_shop_vacation` is not a dependency. While it pauses the shop, customers cannot add
        # anything to the cart.
        is_shop_closed = getattr(website, '_myndaris_is_shop_closed', None)
        if is_shop_closed and is_shop_closed():
            return False
        # sudo: visitors cannot read the delivery methods; they only get the name and the amount.
        # The published methods depend on the website of the context.
        order = self.sudo().with_company(self.company_id).with_context(website_id=website.id)
        methods, is_estimated = order._myndaris_fsb_get_delivery_methods()

        candidates = [
            (method, method._myndaris_fsb_get_progress(order))
            for method in methods.filtered_domain(methods._myndaris_fsb_threshold_domain())
            if not method._myndaris_fsb_is_always_free(order)
        ]
        if not candidates:
            return False
        # The closest one. `min` keeps the order of the delivery methods when there is a tie.
        method, progress = min(
            candidates, key=lambda candidate: (not candidate[1]['reached'], candidate[1]['missing']))
        return {
            **progress,
            **website._myndaris_fsb_get_style(),
            'text': website._myndaris_fsb_get_text(
                progress, order.currency_id, method.name, name_method=len(methods) > 1),
            'note': (
                self.env._("It depends on your delivery address.")
                if is_estimated and method._myndaris_fsb_is_address_dependent() else ''
            ),
        }

    def _myndaris_fsb_has_shipping_reward(self):
        """Whether a promotion already pays the delivery, which the cart shows by itself."""
        self.ensure_one()
        # `reward_id` is added by `sale_loyalty`, which is not a dependency.
        return 'reward_id' in self.order_line._fields and any(
            line.reward_id.reward_type == 'shipping' for line in self.order_line)

    def _myndaris_fsb_get_delivery_methods(self):
        """Return the delivery methods for the order, and whether they are only an estimate.

        Before the visitor enters an address, Odoo finds no method that is limited to some
        countries. The country is estimated then, and states and zip codes are not checked.
        """
        self.ensure_one()
        website = self.website_id
        is_anonymous = self.partner_id == website.user_id.partner_id
        if self.partner_shipping_id.country_id and not is_anonymous:
            return self._get_delivery_methods(), False

        DeliveryCarrier = self.env['delivery.carrier']
        if not website.myndaris_fsb_without_address:
            return DeliveryCarrier, True
        country = website._myndaris_fsb_get_estimated_country()
        # Same search as `_get_delivery_methods` in `website_sale`.
        methods = DeliveryCarrier.search([
            ('website_published', '=', True),
            *DeliveryCarrier._check_company_domain(self.company_id),
        ])
        return methods.filtered(
            lambda method: method._myndaris_fsb_match_without_address(self, country)), True
