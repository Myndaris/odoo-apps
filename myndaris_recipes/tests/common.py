class RecipeMixin:
    _test_user_groups = None

    @classmethod
    def _create_recipe(cls, **values):
        gram, spoon, clove = (cls.env.ref(f'myndaris_recipes.recipe_unit_{name}') for name in ('g', 'tsp', 'clove'))
        return cls.env['myndaris.recipe'].create({
            'name': "Lemon Cake",
            'is_published': True,
            'summary': "Soft and easy.",
            'servings': 4,
            'prep_time': 20,
            'cook_time': 45,
            'difficulty': 'easy',
            'category_ids': [(6, 0, cls.env.ref('myndaris_recipes.recipe_category_desserts').ids)],
            'diet_ids': [(6, 0, cls.env.ref('myndaris_recipes.recipe_diet_vegetarian').ids)],
            'ingredient_ids': [
                (0, 0, {'sequence': 1, 'name': "Flour", 'quantity': 200, 'unit_id': gram.id, 'note': "sifted"}),
                (0, 0, {'sequence': 2, 'name': "Yeast", 'quantity': 1.5, 'unit_id': spoon.id}),
                (0, 0, {'sequence': 3, 'name': "For the syrup", 'display_type': 'section'}),
                (0, 0, {'sequence': 4, 'name': "Lemon", 'quantity': 0.5}),
                (0, 0, {'sequence': 5, 'name': "Garlic", 'quantity': 2, 'unit_id': clove.id}),
                (0, 0, {'sequence': 6, 'name': "Salt"}),
            ],
            'step_ids': [
                (0, 0, {'sequence': 1, 'description': "Mix everything."}),
                (0, 0, {'sequence': 2, 'name': "Bake", 'description': "Bake until golden.", 'timer': 45}),
            ],
            **values,
        })
