from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from .common import RecipeMixin


@tagged('post_install', '-at_install')
class TestRecipe(RecipeMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.recipe = cls._create_recipe()

    def test_total_time(self):
        self.recipe.rest_time = 30
        self.assertEqual(self.recipe.total_time, 95)
        self.assertEqual(self.recipe._format_minutes(95), "1 h 35 min")
        self.assertEqual(self.recipe._format_minutes(120), "2 h")
        self.assertEqual(self.recipe._format_minutes(5), "5 min")

    def test_quantities(self):
        flour, yeast, _title, lemon, garlic, salt = self.recipe.ingredient_ids
        self.assertEqual(flour._format_quantity(), "200")
        self.assertEqual(yeast._format_quantity(), "1½")
        self.assertEqual(lemon._format_quantity(), "½")
        self.assertEqual(salt._format_quantity(), "")
        self.assertEqual((yeast._get_unit_name(), garlic._get_unit_name()), ("teaspoons", "cloves"))
        garlic.quantity = 0.5
        self.assertEqual(garlic._get_unit_name(), "clove")
        garlic.quantity = 0.33
        self.assertEqual(garlic._format_quantity(), "⅓")
        flour.quantity = 0.5
        self.assertEqual(flour._format_quantity(), "0.5", "Grams do not use fractions")
        garlic.quantity = 1.9
        self.assertEqual(garlic._format_quantity(), "1.9", "It is not close to any fraction")

    def test_quantity_in_another_language(self):
        self.env['res.lang']._activate_lang('es_ES')
        flour = self.recipe.ingredient_ids[0].with_context(lang='es_ES')
        flour.quantity = 1200.5
        self.assertEqual(flour._format_quantity(), "1200,5")
        self.assertEqual(flour._format_quantity(plain=True), "1200.5")

    def test_text_of_ingredient(self):
        lines = self.recipe.ingredient_ids
        self.assertEqual(lines[0]._get_text(), "200 g Flour, sifted")
        self.assertEqual(lines[1]._get_text(), "1 1/2 teaspoons Yeast")
        self.assertEqual(lines[5]._get_text(), "Salt")
        lines[5].unit_id = lines[1].unit_id
        self.assertEqual(lines[5]._get_text(), "Salt", "Without a quantity, the page does not show the unit")

    def test_text_of_ingredient_in_spanish(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.env['ir.module.module']._load_module_terms(['myndaris_recipes'], ['es_ES'])
        _flour, yeast, _title, lemon, garlic, salt = self.recipe.ingredient_ids.with_context(lang='es_ES')
        yeast.name, lemon.name, garlic.name, salt.name = "levadura", "limón", "ajo", "sal"
        self.assertEqual(yeast._get_text(), "1 1/2 cucharaditas de levadura")
        self.assertEqual(lemon._get_text(), "1/2 limón")
        self.assertEqual(garlic._get_text(), "2 dientes de ajo")
        self.assertEqual(salt._get_text(), "sal")
        garlic.name = "(10 g) de ajo"
        self.assertEqual(garlic._get_text(), "2 dientes (10 g) de ajo")

    def test_groups(self):
        first, second = self.recipe._get_ingredient_groups()
        self.assertFalse(first[0])
        self.assertEqual(first[1].mapped('name'), ["Flour", "Yeast"])
        self.assertEqual(second[0].name, "For the syrup")
        self.assertEqual(second[1].mapped('name'), ["Lemon", "Garlic", "Salt"])
        self.recipe.ingredient_ids.filtered(lambda line: not line.display_type).unlink()
        self.assertEqual(self.recipe._get_ingredient_groups(), [])

    def test_nutrition(self):
        self.assertEqual(self.recipe._get_nutrition(), [])
        self.recipe.write({'calories': 320, 'fat': 12.5, 'sugars': 8})
        self.assertEqual([value[2] for value in self.recipe._get_nutrition()], ["320 kcal", "12.5 g", "8 g"])

    def test_structured_data(self):
        self.recipe.write({
            'servings_unit': "slices", 'cuisine': "Italian", 'calories': 320, 'salt': 1,
            'website_meta_keywords': "quick, summer"})
        data = self.recipe._get_structured_data('https://example.com/recipes/lemon-cake-1', self.website)
        self.assertEqual(data['@type'], 'Recipe')
        self.assertEqual(data['name'], "Lemon Cake")
        self.assertEqual((data['prepTime'], data['cookTime'], data['totalTime']), ('PT20M', 'PT45M', 'PT65M'))
        self.assertEqual(data['recipeYield'], ["4", "4 slices"])
        self.assertEqual(data['recipeCategory'], ["Desserts"])
        self.assertEqual(data['recipeCuisine'], "Italian")
        self.assertEqual(data['keywords'], "quick, summer")
        self.assertEqual(data['suitableForDiet'], ['https://schema.org/VegetarianDiet'])
        self.assertEqual(data['nutrition'], {'@type': 'NutritionInformation', 'calories': "320 calories"})
        self.assertEqual(len(data['recipeIngredient']), 5, "The titles of the groups are not ingredients")
        self.assertEqual(data['recipeInstructions'][1], {
            '@type': 'HowToStep',
            'url': 'https://example.com/recipes/lemon-cake-1#step-2',
            'name': "Bake",
            'text': "Bake until golden.",
        })
        self.assertEqual(data['author']['@type'], 'Organization')
        self.assertNotIn('image', data)
        self.recipe.author = "Ana Example"
        data = self.recipe._get_structured_data('https://example.com/recipes/lemon-cake-1', self.website)
        self.assertEqual(data['author'], {'@type': 'Person', 'name': "Ana Example"})

    def test_structured_data_without_english(self):
        """ The numbers for search engines have a decimal point, also if English is not active. """
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.env['website'].search([]).write({'language_ids': [(6, 0, spanish.ids)], 'default_lang_id': spanish.id})
        for model in ('res.users', 'res.partner'):
            self.env[model].with_context(active_test=False).search([]).write({'lang': 'es_ES'})
        self.env.ref('base.lang_en').active = False
        recipe = self.recipe.with_context(lang='es_ES')
        recipe.fat = 12.5
        self.assertEqual([value[2] for value in recipe._get_nutrition()], ["12,5 g"])
        data = recipe._get_structured_data('https://example.com/recipes/lemon-cake-1', self.website)
        self.assertEqual(data['nutrition']['fatContent'], "12.5 g")

    def test_missing_for_google(self):
        self.assertEqual(self.recipe.google_missing, "photo")
        empty = self.env['myndaris.recipe'].create({'name': "Empty"})
        self.assertEqual(empty.google_missing, "photo, summary, times, ingredients, steps, category")
        self.assertFalse(empty.is_published)

    def test_copy(self):
        copy = self.recipe.copy()
        self.assertEqual(copy.name, "Lemon Cake (copy)")
        self.assertFalse(copy.is_published)
        self.assertEqual(copy.ingredient_ids.mapped('name'), self.recipe.ingredient_ids.mapped('name'))
        self.assertEqual(copy.step_ids.mapped('name'), self.recipe.step_ids.mapped('name'))
        self.assertEqual(copy.step_ids.mapped('description'), self.recipe.step_ids.mapped('description'))

    def test_publish_button(self):
        self.recipe.website_publish_button()
        self.assertFalse(self.recipe.is_published)
        self.recipe.website_publish_button()
        self.assertTrue(self.recipe.is_published)

    def test_related(self):
        category = self.recipe.category_ids
        other, same = self.env['myndaris.recipe'].create([
            {'name': "Soup", 'is_published': True, 'date': '2030-01-01'},
            {'name': "Biscuits", 'is_published': True, 'date': '2020-01-01', 'category_ids': [(6, 0, category.ids)]},
        ])
        self.env['myndaris.recipe'].create({'name': "Draft", 'category_ids': [(6, 0, category.ids)]})
        self.assertEqual(self.recipe._get_related(self.website, limit=2), same + other)
        self.assertEqual(self.recipe._get_related(self.website, limit=1), same)

    @mute_logger('odoo.sql_db')
    def test_wrong_numbers(self):
        for values in ({'servings': 0}, {'prep_time': -1}, {'fat': -1}):
            with self.assertRaises(IntegrityError), self.env.cr.savepoint():
                self.recipe.write(values)
                self.env.flush_all()

    def test_rights(self):
        employee = new_test_user(self.env, 'recipe_employee', groups='base.group_user')
        editor = new_test_user(self.env, 'recipe_editor', groups='base.group_user,website.group_website_designer')
        self.recipe.with_user(editor).write({
            'name': "Orange Cake", 'step_ids': [(0, 0, {'description': "Serve."})], 'is_published': False})
        self.assertEqual(self.recipe.with_user(employee).name, "Orange Cake")
        with self.assertRaises(AccessError):
            self.recipe.with_user(employee).name = "Changed"
        public = self.env.ref('base.public_user')
        for records in (self.recipe, self.recipe.ingredient_ids, self.recipe.step_ids):
            with self.assertRaises(AccessError):
                records.with_user(public).read(['name'])
        self.recipe.is_published = True
        for records in (self.recipe, self.recipe.ingredient_ids, self.recipe.step_ids):
            self.assertTrue(records.with_user(public).read(['name']))
            with self.assertRaises(AccessError):
                records.with_user(public).write({'name': "Changed"})

    def test_website_of_another_company(self):
        """ Customers can visit the websites of all the companies; employees only manage those of their own. """
        self.recipe.website_id = self.env['website'].create({
            'name': "Other Website", 'company_id': self.env['res.company'].create({'name': "Other Company"}).id})
        customer = new_test_user(self.env, 'recipe_customer', groups='base.group_portal')
        employee = new_test_user(self.env, 'recipe_employee', groups='base.group_user')
        for records in (self.recipe, self.recipe.ingredient_ids, self.recipe.step_ids):
            self.assertTrue(records.with_user(customer).read(['name']))
            with self.assertRaises(AccessError):
                records.with_user(employee).read(['name'])
        self.recipe.is_published = False
        with self.assertRaises(AccessError):
            self.recipe.with_user(customer).read(['name'])

    def test_shop_column_in_a_new_recipe(self):
        """ The column of the shop products is there before saving the recipe. """
        for has_shop in (True, False):
            with patch.object(self.env.registry['myndaris.recipe'], '_has_shop', lambda self, value=has_shop: value):
                self.assertEqual(Form(self.env['myndaris.recipe']).has_shop, has_shop)

    def test_product_after_uninstalling_the_shop(self):
        line = self.recipe.ingredient_ids[0]
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE myndaris_recipe_ingredient SET product_ref = 'missing.model,1' WHERE id = %s", [line.id])
        line.invalidate_recordset()
        self.assertFalse(line.product_ref)
        self.assertFalse(line.read(['product_ref'])[0]['product_ref'])
        self.assertEqual(self.recipe._get_shop_products(self.website), [])
