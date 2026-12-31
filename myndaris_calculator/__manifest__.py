{
    'name': "Website Calculator Block",
    'summary': "Price, savings and quantity calculators for your website: your own fields and formulas, live results and quote requests",
    'description': """
Build your own calculators in the backend, with numbers, sliders, choices, checkboxes and formulas,
and place them on any page with a website builder block. Each one also has its own page. The visitor
sees the result at once, can print it and can send it to you as a quote request.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/myndaris_calculator_security.xml',
        'security/ir.model.access.csv',
        'views/calculator_request_views.xml',
        'views/calculator_views.xml',
        'views/res_config_settings_views.xml',
        'views/website_templates.xml',
        'views/snippets.xml',
        'data/calculator_examples.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_calculator/static/src/scss/calculator.scss',
            'myndaris_calculator/static/src/js/formula.js',
            'myndaris_calculator/static/src/js/calculator_card.js',
            'myndaris_calculator/static/src/js/calculator.js',
        ],
        'website.assets_inside_builder_iframe': [
            'myndaris_calculator/static/src/js/calculator.edit.js',
        ],
        'website.website_builder_assets': [
            'myndaris_calculator/static/src/website_builder/calculator_option_plugin.js',
            'myndaris_calculator/static/src/website_builder/calculator_option.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
