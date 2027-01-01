from odoo import fields, models


class ProductPublicCategory(models.Model):
    _inherit = 'product.public.category'

    myndaris_embed_count = fields.Integer(
        string="Product Embeds", compute='_compute_myndaris_embed_count',
        groups='sales_team.group_sale_manager,website.group_website_designer')

    def _compute_myndaris_embed_count(self):
        groups = self.env['myndaris.product.embed']._read_group(
            [('source', '=', 'category'), ('category_id', 'in', self.ids)], ['category_id'], ['__count'])
        counts = {category.id: count for category, count in groups}
        for category in self:
            category.myndaris_embed_count = counts.get(category._origin.id, 0)

    def action_myndaris_product_embed(self):
        """ Open the embeds of the category. The first time one is created, so that its code is ready. """
        self.ensure_one()
        return self.env['myndaris.product.embed']._open_or_create(
            [('source', '=', 'category'), ('category_id', '=', self.id)],
            {'source': 'category', 'category_id': self.id, 'layout': 'grid'}, self.website_id)
