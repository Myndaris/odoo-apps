{
    'name': "Online Petition Page",
    'summary': "Collect signatures on your website: goal, counter, sign form, email confirmation and share links",
    'description': """
Petitions and signature campaigns for the Odoo website: one page per petition with its text, goal, counter,
progress bar and sign form, and a page with all of them. A signature only counts when the signer confirms it by
email. In Odoo: signatures without duplicates, export, news for the signers and automatic deletion of the
personal data.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website', 'mail'],
    'data': [
        'security/petition_groups.xml',
        'security/ir.model.access.csv',
        'security/petition_security.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'data/website_menu_data.xml',
        'views/petition_signature_views.xml',
        'views/petition_news_views.xml',
        'views/petition_views.xml',
        'views/res_config_settings_views.xml',
        'views/petition_templates.xml',
        'views/petition_signature_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_petition/static/src/js/petition_page.js',
            'myndaris_petition/static/src/js/petition_start.js',
            'myndaris_petition/static/src/scss/petitions.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
