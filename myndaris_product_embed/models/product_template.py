from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    myndaris_embed_count = fields.Integer(
        string="Product Embeds", compute='_compute_myndaris_embed_count',
        groups='sales_team.group_sale_manager,website.group_website_designer')

    def _compute_myndaris_embed_count(self):
        for product in self:
            product.myndaris_embed_count = self.env['myndaris.product.embed'].search_count(
                product._get_myndaris_embed_domain())

    def _get_myndaris_embed_domain(self):
        """ Return the domain of the embeds of this product alone, without the groups that include it. """
        return [
            ('source', '=', 'products'),
            ('product_ids', 'in', self.ids),
            ('product_ids', 'not any', [('id', 'not in', self.ids)]),
        ]

    def action_myndaris_product_embed(self):
        """ Open the embeds of the product. The first time one is created, so that its code is ready.

        With several products, create an embed that shows them together.
        """
        Embed = self.env['myndaris.product.embed']
        values = {'source': 'products', 'product_ids': self.ids, 'layout': 'card' if len(self) == 1 else 'grid'}
        domain = self._get_myndaris_embed_domain() if len(self) == 1 else None
        return Embed._open_or_create(domain, values, self.website_id[:1])
