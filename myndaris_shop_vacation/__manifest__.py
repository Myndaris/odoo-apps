{
    'name': "Shop Holiday Mode",
    'summary': "Close your online shop between two dates, or keep selling and tell customers that orders ship when you are back",
    'description': """
Between two dates, the Odoo online shop stays visible but customers cannot buy, or they can buy and
are told that their order will be shipped when you are back. The notice is shown in the shop, the
cart and the checkout, and it switches on and off by itself in the time zone of your company.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'views/res_config_settings_views.xml',
        'views/templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_shop_vacation/static/src/scss/shop_vacation.scss',
            'myndaris_shop_vacation/static/src/js/shop_vacation.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
