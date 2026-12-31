from odoo import fields, models


class WorkshopService(models.Model):
    _name = 'myndaris.workshop.service'
    _description = "Common Job"
    _order = 'sequence, name'

    def _default_labour_product_id(self):
        return self.env.ref('myndaris_workshop.product_labour', raise_if_not_found=False)

    name = fields.Char(string="Job", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    labour_product_id = fields.Many2one(
        comodel_name='product.product',
        string="Labour Product",
        domain=[('type', '=', 'service'), ('sale_ok', '=', True)],
        default=_default_labour_product_id,
        ondelete='restrict',
        help="Its sales price is the price per hour.",
    )
    labour_hours = fields.Float(string="Labour Hours", default=1.0)
    part_ids = fields.One2many(
        comodel_name='myndaris.workshop.service.part',
        inverse_name='service_id',
        string="Parts",
        copy=True,
    )

    def _prepare_estimate_lines(self, lang=None):
        """Return the values of the quotation lines of the jobs: first the labour, then the parts."""
        lines = []
        for service in self.with_context(lang=lang or self.env.lang):
            labour = service.labour_product_id
            if labour and service.labour_hours > 0:
                lines.append({
                    'product_id': labour.id,
                    'name': f"{labour.name}: {service.name}",
                    'product_uom_qty': service.labour_hours,
                })
            lines += [
                {'product_id': part.product_id.id, 'product_uom_qty': part.quantity}
                for part in service.part_ids
            ]
        return lines


class WorkshopServicePart(models.Model):
    _name = 'myndaris.workshop.service.part'
    _description = "Part of a Common Job"
    _rec_name = 'product_id'
    _order = 'sequence, id'

    service_id = fields.Many2one(
        comodel_name='myndaris.workshop.service', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one(
        comodel_name='product.product',
        string="Part",
        required=True,
        domain=[('sale_ok', '=', True)],
        ondelete='restrict',
    )
    quantity = fields.Float(default=1.0, required=True)
