from odoo import api, fields, models
from odoo.tools.translate import html_translate

from .recipe_ingredient import format_number


class Recipe(models.Model):
    _name = 'myndaris.recipe'
    _description = "Recipe"
    _inherit = ['image.mixin', 'website.seo.metadata', 'website.published.multi.mixin']
    _order = 'sequence, date desc, id desc'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    date = fields.Date(string="Publication Date", required=True, default=fields.Date.context_today, copy=False)
    author = fields.Char(help="Name that visitors see. If it is empty, the recipe is signed by your website.")
    summary = fields.Text(
        translate=True, help="One or two sentences that make people want to cook it. Search engines show them too.")

    category_ids = fields.Many2many(
        'myndaris.recipe.category', 'myndaris_recipe_category_rel', 'recipe_id', 'category_id', string="Categories")
    diet_ids = fields.Many2many(
        'myndaris.recipe.diet', 'myndaris_recipe_diet_rel', 'recipe_id', 'diet_id', string="Diets")
    cuisine = fields.Char(translate=True, help="Where the dish comes from, for example: Italian.")
    difficulty = fields.Selection([('easy', "Easy"), ('medium', "Medium"), ('hard', "Hard")])

    prep_time = fields.Integer(string="Preparation (min)")
    cook_time = fields.Integer(string="Cooking (min)")
    rest_time = fields.Integer(string="Resting (min)", help="Time in the fridge, rising, cooling…")
    total_time = fields.Integer(string="Total (min)", compute='_compute_total_time', store=True)

    servings = fields.Integer(required=True, default=4)
    servings_unit = fields.Char(
        string="Unit of the Servings", translate=True,
        help="Only if the recipe is not measured in servings, for example: cookies.")
    ingredient_ids = fields.One2many('myndaris.recipe.ingredient', 'recipe_id', string="Ingredients", copy=True)
    step_ids = fields.One2many('myndaris.recipe.step', 'recipe_id', string="Steps", copy=True)
    tips = fields.Html(translate=html_translate, sanitize_attributes=False, sanitize_form=False)
    allergens = fields.Char(translate=True, help="Written by you. It is shown under the ingredients.")
    description = fields.Html(
        string="Article", translate=html_translate, sanitize_overridable=True, sanitize_attributes=False,
        sanitize_form=False, help="Story, video or photos. It is shown under the recipe.")

    calories = fields.Integer(string="Energy (kcal)")
    fat = fields.Float(string="Fat (g)")
    saturated_fat = fields.Float(string="Saturated Fat (g)")
    carbohydrates = fields.Float(string="Carbohydrates (g)")
    sugars = fields.Float(string="Sugars (g)")
    fibre = fields.Float(string="Fibre (g)")
    protein = fields.Float(string="Protein (g)")
    salt = fields.Float(string="Salt (g)")

    # In 18.0 the form of a new record reads the default value, not the computed one
    has_shop = fields.Boolean(compute='_compute_has_shop', default=lambda self: self._has_shop())
    google_missing = fields.Char(string="Missing for Google", compute='_compute_google_missing')

    _sql_constraints = [
        ('servings_positive', 'CHECK(servings > 0)', "The recipe must be for one serving or more."),
        ('times_not_negative', 'CHECK(prep_time >= 0 AND cook_time >= 0 AND rest_time >= 0)', "The times cannot be negative."),
        ('nutrition_not_negative', 'CHECK(calories >= 0 AND fat >= 0 AND saturated_fat >= 0 AND carbohydrates >= 0 AND sugars >= 0'
         ' AND fibre >= 0 AND protein >= 0 AND salt >= 0)', "The nutrition values cannot be negative."),
    ]

    @api.depends('prep_time', 'cook_time', 'rest_time')
    def _compute_total_time(self):
        for recipe in self:
            recipe.total_time = recipe.prep_time + recipe.cook_time + recipe.rest_time

    def _compute_has_shop(self):
        self.has_shop = self._has_shop()

    @api.depends('image_128', 'summary', 'prep_time', 'cook_time', 'ingredient_ids.display_type', 'step_ids', 'category_ids')
    def _compute_google_missing(self):
        """ Name the recommended data that the recipe does not have.
        See https://developers.google.com/search/docs/appearance/structured-data/recipe """
        for recipe in self:
            recipe.google_missing = ', '.join(name for name, value in [
                (self.env._("photo"), recipe.image_128),
                (self.env._("summary"), recipe.summary),
                (self.env._("times"), recipe.prep_time or recipe.cook_time),
                (self.env._("ingredients"), recipe.ingredient_ids.filtered(lambda line: not line.display_type)),
                (self.env._("steps"), recipe.step_ids),
                (self.env._("category"), recipe.category_ids),
            ] if not value)

    def _compute_website_url(self):
        super()._compute_website_url()
        for recipe in self:
            if recipe.id:
                recipe.website_url = '/recipes/%s' % self.env['ir.http']._slug(recipe)

    def write(self, vals):
        if 'active' in vals and not vals['active']:
            vals = {**vals, 'is_published': False}  # Its address must stop working too.
        return super().write(vals)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for recipe, vals in zip(self, vals_list):
                vals['name'] = self.env._("%s (copy)", recipe.name)
        return vals_list

    @api.model
    def _has_shop(self):
        """ Tell if the online shop is installed, without depending on it. """
        return 'product.template' in self.env and 'public_categ_ids' in self.env['product.template']._fields

    # === PUBLIC PAGES === #

    @api.model
    def _format_minutes(self, minutes):
        hours, minutes = divmod(minutes, 60)
        return ' '.join(filter(None, [hours and f'{hours} h', minutes and f'{minutes} min']))

    def _get_nutrition(self, plain=False):
        """ Return the nutrition values that are filled in: name in schema.org, label and text.

        :param bool plain: write the numbers as in English, for the programs that read the page.
        """
        self.ensure_one()
        lang = 'en_US' if plain else None
        values = [
            ('calories', self.env._("Energy"), self.calories, "%s kcal"),
            ('fatContent', self.env._("Fat"), self.fat, "%s g"),
            ('saturatedFatContent', self.env._("of which saturates"), self.saturated_fat, "%s g"),
            ('carbohydrateContent', self.env._("Carbohydrates"), self.carbohydrates, "%s g"),
            ('sugarContent', self.env._("of which sugars"), self.sugars, "%s g"),
            ('fiberContent', self.env._("Fibre"), self.fibre, "%s g"),
            ('proteinContent', self.env._("Protein"), self.protein, "%s g"),
            ('salt', self.env._("Salt"), self.salt, "%s g"),
        ]
        return [
            (key, label, template % format_number(self.env, value, 1, lang=lang))
            for key, label, value, template in values if value
        ]

    def _get_ingredient_groups(self):
        """ Return the ingredients in groups: a line with the title, that can be empty, and its ingredients. """
        self.ensure_one()
        groups = []
        title = ingredients = self.env['myndaris.recipe.ingredient']
        for line in self.ingredient_ids:
            if line.display_type == 'section':
                groups.append((title, ingredients))
                title, ingredients = line, line.browse()
            else:
                ingredients |= line
        groups.append((title, ingredients))
        return [group for group in groups if group[1]]

    def _get_shop_products(self, website):
        """ Return what the page shows of the products of the recipe that are for sale in the online shop. """
        self.ensure_one()
        ids = [line.product_ref.id for line in self.ingredient_ids if line.product_ref]
        if not ids or not self._has_shop() or not website.has_ecommerce_access():
            return []
        products = self.env['product.template'].search([
            ('id', 'in', ids), ('is_published', '=', True), *website.sale_product_domain(),
        ]).sorted(lambda product: ids.index(product.id))
        prices = products._get_sales_prices(website)
        return [{
            'name': product.name,
            'url': product.website_url,
            'image': website.image_url(product, 'image_256'),
            'price': prices[product.id]['price_reduce'],
            'show_price': prices[product.id]['price_reduce'] or not website.prevent_zero_price_sale,
        } for product in products]

    def _get_related(self, website, limit=3):
        """ Return other recipes, first those of the same categories. """
        self.ensure_one()
        domain = [('id', '!=', self.id), *website._get_myndaris_recipes_domain()]
        related = self.search([('category_ids', 'in', self.category_ids.ids), *domain], limit=limit)
        if len(related) < limit:
            related += self.search([('id', 'not in', related.ids), *domain], limit=limit - len(related))
        return related

    def _get_structured_data(self, url, website):
        """ Return the recipe and its place in the website for search engines, with the properties of
        https://developers.google.com/search/docs/appearance/structured-data/recipe """
        self.ensure_one()
        base_url = website.get_base_url()
        data = {
            '@type': 'Recipe',
            '@id': f'{url}#recipe',
            'mainEntityOfPage': url,
            'name': self.name,
            'author': {'@type': 'Person', 'name': self.author} if self.author
                      else {'@type': 'Organization', 'name': website.name, 'url': base_url},
            'datePublished': self.date.isoformat(),
            'recipeYield': [str(self.servings)],
        }
        if self.servings_unit:
            data['recipeYield'].append(f'{self.servings} {self.servings_unit}')
        if self.image_128:
            data['image'] = [
                base_url + website.image_url(self, 'image_1920', size=size) + '&crop=1'
                for size in ('1200x1200', '1200x900', '1200x675')
            ]
        if self.summary:
            data['description'] = self.summary
        if self.prep_time or self.cook_time:
            data['prepTime'] = f'PT{self.prep_time}M'
            data['cookTime'] = f'PT{self.cook_time}M'
        if self.total_time:
            data['totalTime'] = f'PT{self.total_time}M'
        if self.category_ids:
            data['recipeCategory'] = self.category_ids.mapped('name')
        if self.cuisine:
            data['recipeCuisine'] = self.cuisine
        if self.website_meta_keywords:
            data['keywords'] = self.website_meta_keywords
        diets = self.diet_ids.filtered('schema_type')
        if diets:
            data['suitableForDiet'] = [f'https://schema.org/{diet.schema_type}' for diet in diets]
        ingredients = self.ingredient_ids.filtered(lambda line: not line.display_type)
        if ingredients:
            data['recipeIngredient'] = [line._get_text() for line in ingredients]
        if self.step_ids:
            data['recipeInstructions'] = [{
                '@type': 'HowToStep',
                'url': f'{url}#step-{number}',
                **({'name': step.name} if step.name else {}),
                'text': step.description,
                **({'image': base_url + website.image_url(step, 'image_1024')} if step.image_128 else {}),
            } for number, step in enumerate(self.step_ids, start=1)]
        nutrition = {
            key: text.replace('kcal', 'calories') for key, _label, text in self._get_nutrition(plain=True) if key != 'salt'
        }
        if nutrition:
            data['nutrition'] = {'@type': 'NutritionInformation', **nutrition}
        return data

    def _default_website_meta(self):
        res = super()._default_website_meta()
        opengraph, twitter = res['default_opengraph'], res['default_twitter']
        opengraph['og:type'] = 'article'
        opengraph['og:title'] = twitter['twitter:title'] = self.name
        if self.summary:
            opengraph['og:description'] = twitter['twitter:description'] = self.summary
            res['default_meta_description'] = self.summary
        if self.image_128:
            image = self.env['website'].image_url(self, 'image_1024')
            opengraph['og:image'] = twitter['twitter:image'] = image
        return res
