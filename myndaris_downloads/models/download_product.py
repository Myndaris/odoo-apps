from odoo import api, fields, models


class ProductReference(fields.Reference):
    """ Reference to a product that is empty, instead of failing, if the products are uninstalled. """

    def convert_to_record(self, value, record):
        if value and value.split(',')[0] not in record.env:
            return None
        return super().convert_to_record(value, record)


class DownloadProduct(models.Model):
    _name = 'myndaris.download.product'
    _description = "Product of a Document"
    _order = 'sequence, id'

    document_id = fields.Many2one('myndaris.download', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    product_ref = ProductReference(
        selection='_selection_product_ref', string="Shop Product", required=True, index=True,
        help="The document is shown on the page of this product in your online shop.")

    @api.model
    def _selection_product_ref(self):
        return [('product.template', "Product")] if 'product.template' in self.env else []
