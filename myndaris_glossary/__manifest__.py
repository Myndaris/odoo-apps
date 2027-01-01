{
    'name': "Glossary Pages",
    'summary': "Website glossary from A to Z, with automatic links and tooltips in your pages, blog and products",
    'description': """
A glossary or dictionary for the Odoo website: an A-Z index with instant search and categories, and one page per
term with its definition, synonyms, related terms and structured data. The terms are linked automatically the first
time they appear in your pages, blog posts and product descriptions, without changing the stored content.
Includes the import of terms from a CSV file.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'security/glossary_security.xml',
        'data/website_menu_data.xml',
        'views/glossary_actions.xml',
        'wizard/glossary_import_views.xml',
        'views/glossary_term_views.xml',
        'views/glossary_category_views.xml',
        'views/res_config_settings_views.xml',
        'views/glossary_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_glossary/static/src/js/glossary_search.js',
            'myndaris_glossary/static/src/js/glossary_tooltip.js',
            'myndaris_glossary/static/src/scss/glossary.scss',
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
