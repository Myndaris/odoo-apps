{
    'name': "Lowest Price in 30 Days",
    'summary': "Record the online prices and show the lowest price of the last 30 days next to the price reductions",
    'description': """
Keeps a history of the prices applied in the Odoo online shop, per variant and pricelist, and shows
the lowest price of the 30 days before a price reduction on the product page and in the shop
(Article 6a of Directive 98/6/EC, added by the Omnibus Directive (EU) 2019/2161).
The history starts on the day the module is installed.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/price_history_security.xml',
        'data/ir_cron_data.xml',
        'views/price_history_views.xml',
        'views/res_config_settings_views.xml',
        'views/templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_lowest_price/static/src/interactions/website_sale.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
}
