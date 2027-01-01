from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestRecipePaste(TransactionCase):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.recipe = cls.env['myndaris.recipe'].create({'name': "Pasted"})

    def _paste(self, **values):
        self.env['myndaris.recipe.paste'].create({'recipe_id': self.recipe.id, **values}).action_paste()

    def _parse(self, text):
        """ Return the quantity, unit, name and note of one ingredient. """
        line, = self.env['myndaris.recipe.paste'].new({'ingredients': text})._parse_ingredients()
        unit = self.env['myndaris.recipe.unit'].browse(line.get('unit_id'))
        return round(line['quantity'], 3), unit.name or '', line['name'], line['note']

    def test_quantities(self):
        for text, expected in {
            "200 g flour, sifted": (200, 'g', "flour", "sifted"),
            "- 200g flour": (200, 'g', "flour", ""),
            "1/2 tsp. salt": (0.5, 'teaspoon', "salt", ""),
            "2 tablespoons of oil": (2, 'tablespoon', "oil", ""),
            "500 grams sugar": (500, 'g', "sugar", ""),
            "1 1/2 cups of milk": (1.5, 'cup', "milk", ""),
            "1 and 1/2 cups of milk": (1.5, 'cup', "milk", ""),
            "½ lemon": (0.5, '', "lemon", ""),
            "1½ kg potatoes": (1.5, 'kg', "potatoes", ""),
            "0,5 l water": (0.5, 'l', "water", ""),
            "1,000 g bread": (1000, 'g', "bread", ""),
            "1.250 ml stock": (1250, 'ml', "stock", ""),
            "1,000 chickpeas": (1000, '', "chickpeas", ""),
            "1,250 kg flour": (1.25, 'kg', "flour", ""),
            "1.250 l stock": (1.25, 'l', "stock", ""),
            "3 large eggs": (3, '', "large eggs", ""),
            "2 cloves": (2, '', "cloves", ""),
            "Salt and pepper": (0, '', "Salt and pepper", ""),
            "2-3 carrots": (0, '', "2-3 carrots", ""),
            "2 – 3 carrots": (0, '', "2 – 3 carrots", ""),
            "1 to 2 tsp salt": (0, '', "1 to 2 tsp salt", ""),
            "1 or 1½ lemons": (0, '', "1 or 1½ lemons", ""),
            "70% dark chocolate": (0, '', "70% dark chocolate", ""),
        }.items():
            with self.subTest(text=text):
                self.assertEqual(self._parse(text), expected)

    def test_spanish(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.env['ir.module.module']._load_module_terms(['myndaris_recipes'], ['es_ES'])
        self.assertEqual(self._parse("2 cucharadas de aceite"), (2, 'tablespoon', "aceite", ""), "Any active language")
        self.env = self.env(context={**self.env.context, 'lang': 'es_ES'})
        for text, expected in {
            "2 cdas. de aceite": (2, 'cucharada', "aceite", ""),
            "2 cucharadas soperas de azúcar": (2, 'cucharada', "azúcar", ""),
            "500 gr de harina": (500, 'g', "harina", ""),
            "1,250 kg de harina, tamizada": (1.25, 'kg', "harina", "tamizada"),
            "1.250 l de caldo": (1.25, 'l', "caldo", ""),
            "1 y ½ tazas de leche": (1.5, 'taza', "leche", ""),
            "2 dientes de ajo picados": (2, 'diente', "ajo picados", ""),
            "1 lata (400 g) de tomate": (1, 'lata', "(400 g) de tomate", ""),
            "1 a 2 cucharadas de miel": (0, '', "1 a 2 cucharadas de miel", ""),
            # It would be written "2 cucharadas de colmadas de azúcar" if it were divided.
            "2 cucharadas colmadas de azúcar": (2, '', "cucharadas colmadas de azúcar", ""),
        }.items():
            with self.subTest(text=text):
                self.assertEqual(self._parse(text), expected)

    def test_whole_recipe(self):
        self._paste(ingredients="For the dough:\n\n• 2 eggs\n• 100 g sugar", steps="1. Beat the eggs.\n2) Add the sugar.")
        lines = self.recipe.ingredient_ids
        self.assertEqual(lines.mapped('name'), ["For the dough", "eggs", "sugar"])
        self.assertEqual(lines.mapped('display_type'), ['section', False, False])
        self.assertEqual(self.recipe.step_ids.mapped('description'), ["Beat the eggs.", "Add the sugar."])

    def test_steps_in_paragraphs(self):
        self._paste(steps="Beat the eggs\nwith the sugar.\n\nBake for 40 minutes.\n")
        self.assertEqual(self.recipe.step_ids.mapped('description'), ["Beat the eggs\nwith the sugar.", "Bake for 40 minutes."])

    def test_step_that_starts_with_a_number(self):
        self._paste(steps="10 minutes later, add the salt.\nServe.")
        self.assertEqual(self.recipe.step_ids[0].description, "10 minutes later, add the salt.")

    def test_add_and_replace(self):
        self._paste(ingredients="2 eggs", steps="Beat.")
        self._paste(ingredients="1 lemon")
        self.assertEqual(self.recipe.ingredient_ids.mapped('name'), ["eggs", "lemon"])
        self._paste(ingredients="3 oranges", replace=True)
        self.assertEqual(self.recipe.ingredient_ids.mapped('name'), ["oranges"])
        self.assertEqual(self.recipe.step_ids.mapped('description'), ["Beat."], "Nothing was pasted in the steps")

    def test_empty(self):
        with self.assertRaises(UserError):
            self._paste(ingredients=" \n", steps="")
