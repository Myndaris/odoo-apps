from odoo import fields, models


class RecipeCategory(models.Model):
    _name = 'myndaris.recipe.category'
    _description = "Recipe Category"
    _inherit = ['website.seo.metadata']
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    description = fields.Text(
        translate=True, help="Shown under the title in the page of the category. Search engines use it too.")
    recipe_ids = fields.Many2many(
        'myndaris.recipe', 'myndaris_recipe_category_rel', 'category_id', 'recipe_id', string="Recipes")

    def _default_website_meta(self):
        res = super()._default_website_meta()
        if self.description:
            res['default_opengraph']['og:description'] = self.description
            res['default_twitter']['twitter:description'] = self.description
            res['default_meta_description'] = self.description
        return res
