{
    'name': "Quick Order Form",
    'summary': "B2B quick order page: customers order by SKU, barcode or pasted CSV list and fill the cart at once",
    'description': """
Fast order page for the customers who already know what they want. They write references, barcodes or names with the
keyboard, paste two columns from a spreadsheet or open a CSV file, see their own prices and the stock, and add
everything to the normal Odoo cart with one button. Signed-in customers also have the products they usually buy and
saved lists that can be shared inside their company.
""",
    'version': '18.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/quick_order_security.xml',
        'data/website_menu_data.xml',
        'views/quick_order_list_views.xml',
        'views/quick_order_templates.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_quick_order/static/src/scss/quick_order.scss',
            'myndaris_quick_order/static/src/js/quick_order_form.js',
            'myndaris_quick_order/static/src/js/quick_order_start.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
}
