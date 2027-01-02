{
    'name': "Dispatch Countdown",
    'summary': "Order within 2 h 14 min and it ships today: shipping cut-off countdown and estimated delivery date "
               "on the product page and in the cart",
    'description': """
Tells the customers of the online shop when their order leaves and when it arrives, with the cut-off time of
each weekday, the holidays, the preparation days and the transit days of your business. The countdown is
calculated on the server for the real next dispatch, so it is the same for everybody and never restarts. The
estimate is saved in the order, and a preview shows what a customer would see at any day and time.
""",
    'version': '18.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/dispatch_rules.xml',
        'views/dispatch_message_templates.xml',
        'views/website_templates.xml',
        'views/portal_templates.xml',
        'wizard/dispatch_preview_views.xml',
        'views/dispatch_timetable_views.xml',
        'views/product_views.xml',
        'views/sale_order_views.xml',
        'views/res_config_settings_views.xml',
        'data/dispatch_timetable_data.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_dispatch_timer/static/src/scss/dispatch_timer.scss',
        ],
        'web.assets_frontend': [
            'myndaris_dispatch_timer/static/src/scss/dispatch_timer.scss',
            'myndaris_dispatch_timer/static/src/js/dispatch_timer.js',
            'myndaris_dispatch_timer/static/src/js/website_sale.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
