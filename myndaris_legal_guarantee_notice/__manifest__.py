{
    'name': "EU Legal Guarantee Notice",
    'summary': "Show the official EU notice on the legal guarantee and the GARAN label in your online shop",
    'description': """
Shows the harmonised notice on the legal guarantee of conformity in the Odoo online shop, with the
official files of the European Commission in the language of the customer, and the harmonised label
(EU GARAN label) of the products whose producer offers a commercial guarantee of durability.

Directive 2011/83/EU, as amended by Directive (EU) 2024/825, and Commission Implementing Regulation
(EU) 2025/1960, applicable from 27 September 2026.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'views/product_template_views.xml',
        'views/res_config_settings_views.xml',
        'views/website_templates.xml',
        'views/website_sale_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_legal_guarantee_notice/static/src/scss/legal_guarantee.scss',
            'myndaris_legal_guarantee_notice/static/src/js/legal_guarantee.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
