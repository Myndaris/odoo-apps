{
    'name': "Bio Links Page",
    'summary': "Link in bio page for Instagram, TikTok and other profiles, on your own website, with QR code and statistics",
    'description': """
Link in bio pages hosted on the Odoo website, at /links/your-name: photo or logo, short text, buttons in
the order you choose, social icons, five ready-made styles and your own colors. Buttons can be shown only
between two dates. It counts views and clicks per day as totals, without cookies, and gives the QR code.
""",
    'version': '18.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'security/bio_links_security.xml',
        'views/bio_stat_views.xml',
        'views/bio_page_views.xml',
        'views/bio_page_icons.xml',
        'views/bio_page_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_bio_links/static/src/preview/bio_preview.js',
            'myndaris_bio_links/static/src/preview/bio_preview.xml',
            'myndaris_bio_links/static/src/preview/bio_preview.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
