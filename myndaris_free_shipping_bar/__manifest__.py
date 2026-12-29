{
    'name': "Free Shipping Bar",
    'summary': "Show in the cart how much is left to get free shipping, using the amounts of your delivery methods",
    'description': """
Shows a message and a progress bar in the cart with the amount that is left to get free shipping.
The amount is read from the option "Free if order amount is above" of the delivery methods, so there
is nothing to enter twice. Texts and colors can be changed for each website.
""",
    'version': '20.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'views/website_views.xml',
        'views/res_config_settings_views.xml',
        'views/templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_free_shipping_bar/static/src/scss/free_shipping_bar.scss',
            'myndaris_free_shipping_bar/static/src/interactions/free_shipping_status.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
