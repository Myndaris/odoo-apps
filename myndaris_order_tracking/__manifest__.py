{
    'name': "Track Your Order Page",
    'summary': "Where is my order? A public order tracking page for guests: status, shipments, carrier tracking and notes, without login",
    'description': """
Order tracking page for the Odoo online shop. Customers without an account see how their order is going
with the order number and their email, or with one click from a private link in the emails: steps with
dates, each shipment with its carrier and tracking number, public notes of the shop and contact details.
It never shows addresses, names, phones, prices or documents.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/tracking_security.xml',
        'data/tracking_step_data.xml',
        'data/mail_template_data.xml',
        'wizard/tracking_update_views.xml',
        'views/tracking_step_views.xml',
        'views/sale_order_views.xml',
        'views/delivery_carrier_views.xml',
        'views/res_config_settings_views.xml',
        'views/tracking_templates.xml',
        'views/website_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_order_tracking/static/src/scss/tracking.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'application': False,
}
