from odoo import fields, models


class MyndarisProductCatalogLine(models.Model):
    _name = 'myndaris.product.catalog.line'
    _description = "Product of a Catalog"
    _order = 'sequence, id'
    _rec_name = 'product_tmpl_id'
    _check_company_auto = True

    catalog_id = fields.Many2one('myndaris.product.catalog', string="Catalog", required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='catalog_id.company_id')
    sequence = fields.Integer(default=10)
    product_tmpl_id = fields.Many2one(
        'product.template', string="Product", required=True, index=True, ondelete='cascade', check_company=True,
        domain="[('sale_ok', '=', True)]")
    product_id = fields.Many2one(
        'product.product', string="Only This Variant", index=True, ondelete='cascade', check_company=True,
        domain="[('product_tmpl_id', '=', product_tmpl_id)]",
        help="Leave it empty to print the product with all its variants.")
    image_128 = fields.Image(related='product_tmpl_id.image_128', string="Photo")
    default_code = fields.Char(related='product_tmpl_id.default_code', string="Reference")
    categ_id = fields.Many2one(related='product_tmpl_id.categ_id', string="Category")
