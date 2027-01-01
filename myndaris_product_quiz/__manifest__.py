{
    'name': "Product Finder Quiz",
    'summary': "Guided selling quiz for your eCommerce: a few questions and each visitor gets the products that suit them",
    'description': """
Product recommendation quizzes for the online shop. The visitor answers some questions, with texts or
pictures, and gets the products that suit them best, with the reason, the price and the button to buy.
Page of its own, block for the website editor and anonymous statistics. No external service.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/quiz_security.xml',
        'views/quiz_stat_views.xml',
        'views/quiz_views.xml',
        'views/res_config_settings_views.xml',
        'views/quiz_templates.xml',
        'views/snippets.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_product_quiz/static/src/scss/quiz.scss',
            'myndaris_product_quiz/static/src/js/quiz_widget.js',
            'myndaris_product_quiz/static/src/js/quiz.js',
        ],
        'website.assets_inside_builder_iframe': [
            'myndaris_product_quiz/static/src/js/quiz.edit.js',
        ],
        'website.website_builder_assets': [
            'myndaris_product_quiz/static/src/website_builder/quiz_option_plugin.js',
            'myndaris_product_quiz/static/src/website_builder/quiz_option.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
