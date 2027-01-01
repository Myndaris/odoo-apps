{
    'name': "Downloads Page",
    'summary': "Download center for your website: manuals, catalogs, price lists and forms, with search and versions",
    'description': """
Downloads page for the Odoo website: manuals, catalogs, price lists, certificates, forms and software, with
categories, instant search, filters, versions and one page per document. Choose who can download each one:
everybody, signed-in customers, customers with a tag, or those who fill in a short form. If the online shop is
installed, the documents can also be shown on the product pages.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/download_groups.xml',
        'security/ir.model.access.csv',
        'security/download_security.xml',
        'data/website_menu_data.xml',
        'views/download_version_views.xml',
        'views/download_count_views.xml',
        'views/download_answer_views.xml',
        'views/download_views.xml',
        'views/download_category_views.xml',
        'views/download_menus.xml',
        'views/res_config_settings_views.xml',
        'views/download_templates.xml',
        'views/download_page_templates.xml',
        'views/snippets.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_downloads/static/src/backend/**/*',
        ],
        'web.assets_frontend': [
            'myndaris_downloads/static/src/scss/downloads.scss',
            'myndaris_downloads/static/src/js/downloads_search.js',
            'myndaris_downloads/static/src/js/downloads_block.js',
            'myndaris_downloads/static/src/js/downloads_start.js',
        ],
        'website.assets_inside_builder_iframe': [
            'myndaris_downloads/static/src/js/downloads_start.edit.js',
        ],
        'website.website_builder_assets': [
            'myndaris_downloads/static/src/website_builder/downloads_option_plugin.js',
            'myndaris_downloads/static/src/website_builder/downloads_option.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
