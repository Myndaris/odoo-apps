{
    'name': "PDF Logo Size",
    'summary': "Make the company logo bigger or smaller on invoices, quotations, delivery slips and other PDF reports",
    'description': """
Choose the size and the side of the company logo on every PDF that uses Odoo's document layouts:
invoices, quotations, sales orders, purchase orders, delivery slips... Pick a size or set the
millimeters with a slider, with a live preview, and the text moves down when a tall logo needs it.
Each company has its own settings.
""",
    'version': '19.0.1.0.0',
    'category': 'Productivity',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['web', 'base_setup'],
    'data': [
        'views/report_templates.xml',
        'views/base_document_layout_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_pdf_logo/static/src/logo_slider/*',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
