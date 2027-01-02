{
    'name': "PDF Flipbook Viewer",
    'summary': "Turn your PDF catalog, menu or magazine into an online flipbook with pages that turn",
    'description': """
PDF flipbook viewer for the Odoo website. Upload the PDF of a catalog, brochure, menu or magazine and publish it as a
book with pages that turn: two pages on computers and one on phones, thumbnails, zoom, full screen, keyboard, swipe,
links to a page and its own block for the website editor. Big files are loaded in parts, as their pages are read. It
uses the PDF library that Odoo already includes, without any external service.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'security/flipbook_security.xml',
        'views/flipbook_visit_views.xml',
        'views/flipbook_views.xml',
        'views/flipbook_menus.xml',
        'views/res_config_settings_views.xml',
        'views/flipbook_templates.xml',
        'views/snippets.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_flipbook/static/src/js/flipbook_pdf.js',
            'myndaris_flipbook/static/src/backend/flipbook_pdf_field.js',
        ],
        'web.assets_frontend': [
            'myndaris_flipbook/static/src/scss/flipbook.scss',
            'myndaris_flipbook/static/src/js/flipbook_pdf.js',
            'myndaris_flipbook/static/src/js/flipbook_viewer.js',
            'myndaris_flipbook/static/src/js/flipbook.js',
        ],
        'website.assets_inside_builder_iframe': [
            'myndaris_flipbook/static/src/js/flipbook.edit.js',
        ],
        'website.website_builder_assets': [
            'myndaris_flipbook/static/src/website_builder/flipbook_option_plugin.js',
            'myndaris_flipbook/static/src/website_builder/flipbook_option.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
