from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class MeasuresRequired(UserError):
    """The shop needs the measures of a product. The browser receives the page where they are entered."""

    def __init__(self, message, url):
        super().__init__(message)
        self.context = {'mtm_url': '%s#mtm_title' % url}


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    mtm_show_measures = fields.Boolean("Show the Measures", compute='_compute_mtm_show_measures')

    @api.depends('state', 'order_line.mtm_enabled', 'order_line.mtm_width')
    def _compute_mtm_show_measures(self):
        """The lines have a column to enter the measures that are missing, or to correct them in a confirmed order."""
        for order in self:
            pieces = order.order_line.filtered('mtm_enabled')
            order.mtm_show_measures = bool(pieces) and (order.state == 'sale' or not all(pieces.mapped('mtm_width')))

    def _mtm_get_missing_error(self):
        """Without its measures a product has its lowest price, so the quotation is not ready."""
        missing = self.order_line.filtered(lambda line: line.mtm_enabled and not line.mtm_width)
        if not missing:
            return ''
        return self.env._(
            "Enter the measures of these products before sending or confirming the quotation: %s",
            ", ".join(missing.product_id.mapped('display_name')),
        )

    def action_quotation_send(self):
        message = self.filtered(lambda order: order.state in ('draft', 'sent'))._mtm_get_missing_error()
        if message:
            raise UserError(message)
        return super().action_quotation_send()

    def _confirmation_error_message(self):
        message = super()._confirmation_error_message()
        # An order that a customer has already paid online is never stopped here
        if message or self.env.su:
            return message
        return self._mtm_get_missing_error()

    def _has_to_be_signed(self):
        return super()._has_to_be_signed() and not self._mtm_get_missing_error()

    def _has_to_be_paid(self):
        return super()._has_to_be_paid() and not self._mtm_get_missing_error()

    def _mtm_get_workshop_lines(self):
        """Lines of the workshop sheet: the made-to-measure pieces and the rest of the products."""
        self.ensure_one()
        lines = self.order_line.filtered(lambda line: not line.display_type and line.product_id and line.product_uom_qty > 0)
        pieces = lines.filtered('mtm_enabled')
        others = (lines - pieces).filtered(lambda line: line.product_id.type != 'service')
        return pieces, others

    # -- Online shop ---------------------------------------------------------------------------------------------------

    def _mtm_get_cart_values(self, product, values):
        """Values for the cart line with the measures sent by the visitor. Raise if the product is not made in them."""
        template = product.product_tmpl_id
        if not template.mtm_enabled:
            return {}
        line_values, errors = template._mtm_read_shop_values(values)
        if errors:
            labels = template._mtm_get_labels()
            raise MeasuresRequired("%s\n%s" % (
                self.env._("Enter the measures on the page of the product “%s” to add it to the cart.", template.name),
                "\n".join("%s: %s" % (labels[name], text) if name in labels else text for name, text in errors.items()),
            ), template.website_url)
        return line_values

    def _cart_update(self, product_id, line_id=None, add_qty=0, set_qty=0, **kwargs):
        if add_qty and not line_id:
            kwargs.setdefault('mtm', None)
        return super()._cart_update(product_id, line_id=line_id, add_qty=add_qty, set_qty=set_qty, **kwargs)

    def _cart_find_product_line(self, product_id, line_id=None, *args, **kwargs):
        """Pieces with other measures, extras or reference are different lines of the cart."""
        lines = super()._cart_find_product_line(product_id, line_id, *args, **kwargs)
        if line_id or 'mtm' not in kwargs or kwargs.get('combo_item_id'):
            return lines
        values = self._mtm_get_cart_values(self.env['product.product'].browse(product_id), kwargs['mtm'])
        if not values:
            return lines
        return lines.filtered(lambda line: (
            (line.mtm_width, line.mtm_height, line.mtm_uom, line.mtm_reference or '')
            == (values['mtm_width'], values['mtm_height'], values['mtm_uom'], values['mtm_reference'])
            and set(line.mtm_extra_ids.ids) == set(values['mtm_extra_ids'])
        ))

    def _prepare_order_line_values(self, product_id, *args, **kwargs):
        values = super()._prepare_order_line_values(product_id, *args, **kwargs)
        if not kwargs.get('combo_item_id'):
            product = self.env['product.product'].browse(values['product_id'])
            values.update(self._mtm_get_cart_values(product, kwargs.get('mtm')))
        return values

    def _check_cart_is_ready_to_be_paid(self):
        for line in self.order_line:
            if line.mtm_enabled and line._mtm_get_errors():
                raise ValidationError(self.env._(
                    "“%s” is no longer made in these measures. Remove it from the cart and add it again.",
                    line.product_id.with_context(display_default_code=False).display_name,
                ))
        return super()._check_cart_is_ready_to_be_paid()
