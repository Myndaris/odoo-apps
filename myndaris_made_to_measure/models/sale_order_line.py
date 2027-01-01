from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    mtm_enabled = fields.Boolean("Made to Measure", compute='_compute_mtm_enabled')
    mtm_width = fields.Float("Width", compute='_compute_mtm_measures', store=True, readonly=False, precompute=True)
    mtm_height = fields.Float("Height", compute='_compute_mtm_measures', store=True, readonly=False, precompute=True)
    mtm_uom = fields.Selection(
        [('mm', "mm"), ('cm', "cm"), ('m', "m")],
        string="Unit of the Measures", compute='_compute_mtm_uom', store=True, readonly=False, precompute=True,
    )
    mtm_extra_ids = fields.Many2many(
        'myndaris.mtm.extra', 'myndaris_mtm_extra_sale_order_line_rel', 'line_id', 'extra_id', "Extras",
        compute='_compute_mtm_extra_ids', store=True, readonly=False, precompute=True, ondelete='restrict',
        context={'active_test': False},
    )
    mtm_reference = fields.Char(
        "Reference", compute='_compute_mtm_reference', store=True, readonly=False, precompute=True,
        help="Where the piece goes, for example Kitchen window.",
    )
    mtm_measures = fields.Char("Measures", compute='_compute_mtm_measures_text')

    @api.depends('product_id.mtm_enabled', 'combo_item_id')
    def _compute_mtm_enabled(self):
        for line in self:
            line.mtm_enabled = line.product_id.mtm_enabled and not line.combo_item_id

    @api.depends('product_id')
    def _compute_mtm_measures(self):
        """Keep the measures when the product changes, if the new product can be made with them."""
        for line in self:
            width, height = line.mtm_width, line.mtm_height
            if width and not (line.mtm_enabled and line._mtm_is_size_available()):
                width = height = 0.0
            line.mtm_width = width
            line.mtm_height = height

    @api.depends('product_id')
    def _compute_mtm_uom(self):
        for line in self:
            if not line.mtm_enabled:
                line.mtm_uom = False
            else:
                line.mtm_uom = line.mtm_uom if line.mtm_width and line.mtm_uom else line.product_id.mtm_uom

    @api.depends('product_id')
    def _compute_mtm_extra_ids(self):
        """A new product starts with the options that are selected from the start in its choices."""
        for line in self:
            template = line.product_id.product_tmpl_id
            extras = line.mtm_extra_ids._origin.filtered(
                lambda extra: line.mtm_enabled and extra.product_tmpl_id == template
            )
            line.mtm_extra_ids = extras | template._mtm_get_default_options(extras) if line.mtm_enabled else extras

    @api.depends('product_id')
    def _compute_mtm_reference(self):
        for line in self:
            line.mtm_reference = line.mtm_enabled and line.mtm_reference

    @api.depends('mtm_width', 'mtm_height', 'mtm_uom')
    @api.depends_context('lang')
    def _compute_mtm_measures_text(self):
        for line in self:
            line.mtm_measures = line.product_id.product_tmpl_id._mtm_get_description(
                line.mtm_width, line.mtm_height, line.mtm_uom,
            ) if line.product_id and line.mtm_width else False

    # Neither the product nor the unit are here: when the product changes, the rest is calculated after them.
    @api.constrains('mtm_width', 'mtm_height', 'mtm_extra_ids')
    def _check_mtm_measures(self):
        for line in self:
            if not line.mtm_enabled or not (line.mtm_width or line.mtm_height):
                continue
            errors = line._mtm_get_errors()
            if errors:
                raise ValidationError("%s: %s" % (line.product_id.display_name, line._mtm_join_errors(errors)))

    def _mtm_get_size(self):
        """Measures of the line in the unit that the product has now."""
        self.ensure_one()
        template = self.product_id.product_tmpl_id
        return template._mtm_convert(self.mtm_width, self.mtm_uom), template._mtm_convert(self.mtm_height, self.mtm_uom)

    def _mtm_get_errors(self):
        self.ensure_one()
        return self.product_id.product_tmpl_id._mtm_get_errors(*self._mtm_get_size(), self.mtm_extra_ids._origin)

    def _mtm_is_size_available(self):
        """Whether the product is still made in this size, whatever its extras are."""
        self.ensure_one()
        return not self.product_id.product_tmpl_id._mtm_get_size_errors(*self._mtm_get_size())

    def _mtm_join_errors(self, errors):
        labels = self.product_id.product_tmpl_id._mtm_get_labels()
        return " ".join(
            "%s: %s" % (labels[name], message) if name in labels else message for name, message in errors.items()
        )

    # -- Price and description -----------------------------------------------------------------------------------------

    @api.depends('mtm_width', 'mtm_height', 'mtm_uom', 'mtm_extra_ids')
    def _compute_price_unit(self):
        """The lines whose size is not made any more keep the price they had."""
        unavailable = self.filtered(
            lambda line: line.mtm_enabled and line.mtm_width and line.price_unit and not line._mtm_is_size_available()
        )
        super(SaleOrderLine, self - unavailable)._compute_price_unit()

    def _get_product_price_context(self):
        context = super()._get_product_price_context()
        if self.mtm_enabled and self.mtm_width:
            context = {**context, **self.product_id.product_tmpl_id._mtm_get_price_context(
                *self._mtm_get_size(), self.mtm_extra_ids._origin,
            )}
        return context

    @api.depends('mtm_width', 'mtm_height', 'mtm_uom', 'mtm_extra_ids', 'mtm_reference')
    def _compute_name(self):
        super()._compute_name()

    def _get_sale_order_line_multiline_description_sale(self):
        description = super()._get_sale_order_line_multiline_description_sale()
        if not self.mtm_enabled:
            return description
        lines = self._mtm_get_description_lines() if self.mtm_width else [self.env._("Measures pending")]
        return "\n".join(filter(None, [description, *lines]))

    def _mtm_get_description_lines(self):
        self.ensure_one()
        extras = self.mtm_extra_ids._origin.sudo().sorted()
        lines = [self.product_id.product_tmpl_id._mtm_get_description(self.mtm_width, self.mtm_height, self.mtm_uom)]
        lines += ["%s: %s" % (extra.choice_id.name, extra.name) for extra in extras if extra.choice_id]
        optional = extras.filtered(lambda extra: not extra.choice_id)
        if optional:
            lines.append(self.env._("Extras: %s", ", ".join(optional.mapped('name'))))
        if self.mtm_reference:
            lines.append(self.env._("Reference: %s", self.mtm_reference))
        return lines

    def copy_data(self, default=None):
        """A copy of an old order asks for the measures again if the product is not made in that size any more."""
        vals_list = super().copy_data(default)
        for line, vals in zip(self, vals_list):
            if vals.get('mtm_width') and line.mtm_enabled and line._mtm_get_errors():
                vals.update({'mtm_width': 0.0, 'mtm_height': 0.0, 'mtm_extra_ids': [fields.Command.clear()]})
        return vals_list

    # -- Workshop sheet ------------------------------------------------------------------------------------------------

    def _mtm_get_drawing(self, largest=120):
        """Width and height in pixels of a rectangle with the proportions of the piece."""
        self.ensure_one()
        scale = largest / max(self.mtm_width, self.mtm_height)
        return max(round(self.mtm_width * scale), 12), max(round(self.mtm_height * scale), 12)

    def _mtm_get_area_text(self):
        """Exact area of all the pieces of the line, in square metres."""
        self.ensure_one()
        template = self.product_id.product_tmpl_id
        factor = {'mm': 0.001, 'cm': 0.01, 'm': 1.0}[self.mtm_uom]
        area = self.mtm_width * factor * self.mtm_height * factor * self.product_uom_qty
        return "%s m²" % template._mtm_format(area, digits=2) if area else ""

    # -- Online shop ---------------------------------------------------------------------------------------------------

    def _is_reorder_allowed(self):
        return super()._is_reorder_allowed() and not self.mtm_enabled
