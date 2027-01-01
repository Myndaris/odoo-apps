{
    'name': "Product Catalog PDF",
    'summary': "Make a PDF product catalog or price list with photos, prices, cover and contents, and send it to your customers",
    'description': """
Product catalog in PDF from the products of Odoo: grids, list, data sheets or compact price list, with cover,
table of contents, categories, variants, barcodes, QR codes of the online shop and the prices of any pricelist.
Save it, generate it again when the prices change, send it by email or share it with a private download link.
""",
    'version': '19.0.1.0.0',
    'category': 'Sales/Sales',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['sale_management'],
    'data': [
        'security/ir.model.access.csv',
        'security/product_catalog_security.xml',
        'data/report_paperformat_data.xml',
        'data/ir_cron_data.xml',
        'data/mail_template_data.xml',
        'views/pdf_templates.xml',
        'views/public_templates.xml',
        'views/product_catalog_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_product_catalog/static/src/**/*',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
