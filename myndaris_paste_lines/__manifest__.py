{
    'name': "Paste Order Lines",
    'summary': "Paste products from Excel or Google Sheets into quotations and purchase orders, and check them line by line",
    'description': """
Adds many lines to a quotation or a request for quotation at once: paste the cells of a spreadsheet,
the lines of an e-mail or drop a CSV or XLSX file. The columns are recognised, every line is checked
before it is created, and the last paste can be undone.
""",
    'version': '18.0.1.0.0',
    'category': 'Sales/Sales',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['sale_management', 'purchase'],
    'data': [
        'security/ir.model.access.csv',
        'security/paste_choice_security.xml',
        'views/paste_choice_views.xml',
        'views/purchase_order_views.xml',
        'views/sale_order_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_paste_lines/static/src/**/*',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
