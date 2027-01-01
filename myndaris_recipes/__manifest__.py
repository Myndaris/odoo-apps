{
    'name': "Recipe Pages",
    'summary': "Recipes on your website: servings calculator, cooking mode, print and Google recipe data",
    'description': """
Recipes for the Odoo website: a page with search and filters, and one page per recipe with photos, times,
ingredients that are recalculated for the number of servings, numbered steps, cooking mode, print version
and structured data for the recipe results of Google. If the online shop is installed, the products of the
recipe can be shown at the end.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'security/recipe_security.xml',
        'data/recipe_data.xml',
        'data/website_menu_data.xml',
        'wizard/recipe_paste_views.xml',
        'views/recipe_views.xml',
        'views/recipe_configuration_views.xml',
        'views/res_config_settings_views.xml',
        'views/recipe_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_recipes/static/src/js/quantity.js',
            'myndaris_recipes/static/src/js/wake_lock.js',
            'myndaris_recipes/static/src/js/cooking_mode.js',
            'myndaris_recipes/static/src/js/recipe_page.js',
            'myndaris_recipes/static/src/js/recipe_start.js',
            'myndaris_recipes/static/src/scss/recipes.scss',
            'myndaris_recipes/static/src/scss/recipes_print.scss',
        ],
        'web.assets_backend': [
            'myndaris_recipes/static/src/js/product_field.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
