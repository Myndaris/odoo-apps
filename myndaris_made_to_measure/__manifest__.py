{
    'name': "Made-to-Measure Quotes",
    'summary': "Price by width and height: price table, square metre or linear metre, with extras, in quotations "
               "and online shop. For curtains, blinds, awnings, windows and glass",
    'description': """
Sells products whose price depends on their measures: curtains, blinds, awnings, windows, glass, tables or
signs. Each product has a price table by width and height, that can be pasted from a spreadsheet, or a price
per square metre or linear metre, with minimum and maximum sizes, extras, markup and rounding. The measures
are entered in the quotations and in the online shop with the price at once, and a workshop sheet in PDF
collects the measures and the extras of the order.
""",
    'version': '18.0.1.0.0',
    'category': 'Sales/Sales',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['sale_management', 'website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/mtm_rules.xml',
        'report/mtm_workshop_templates.xml',
        'report/mtm_workshop_reports.xml',
        'views/mtm_choice_views.xml',
        'views/product_template_views.xml',
        'views/sale_order_views.xml',
        'views/website_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_made_to_measure/static/src/core/mtm_numbers.js',
            'myndaris_made_to_measure/static/src/dialog/*',
            'myndaris_made_to_measure/static/src/price_table/*',
            'myndaris_made_to_measure/static/src/scss/mtm_backend.scss',
        ],
        'web.assets_frontend': [
            'myndaris_made_to_measure/static/src/core/mtm_numbers.js',
            'myndaris_made_to_measure/static/src/shop/*',
            'myndaris_made_to_measure/static/src/scss/mtm_shop.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'pre_init_hook': 'pre_init_hook',
    'installable': True,
    'application': False,
}
