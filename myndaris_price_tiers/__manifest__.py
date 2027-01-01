{
    'name': "Quantity Price Table",
    'summary': "Show the quantity discounts of your pricelists as a price table on the product page (tier and volume pricing)",
    'description': """
Shows on the product page of the online shop the prices by quantity that already exist in the
pricelists of Odoo, as a table, as cards or in one line. The visitor sees the saving, chooses a
quantity with one click and reads how many more units are needed for the next price.
It does not create prices: Odoo calculates every price, as in the cart.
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
        'views/website_views.xml',
        'views/templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_price_tiers/static/src/scss/price_tiers.scss',
            'myndaris_price_tiers/static/src/js/price_tiers.js',
            'myndaris_price_tiers/static/src/interactions/price_tiers.js',
            'myndaris_price_tiers/static/src/interactions/website_sale.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
