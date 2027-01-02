{
    'name': "Contact Data Update",
    'summary': "Ask customers and vendors to check and correct their own contact details with a private link, and approve each change",
    'description': """
Keeps the contact list correct by asking the customers and the vendors themselves. They receive an
email with a private link, see the details that the company has, and confirm or correct them without
an account. Nothing changes by itself: each answer is reviewed with the old and the new values side
by side.
""",
    'version': '19.0.1.0.0',
    'category': 'Sales/CRM',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['contacts', 'portal'],
    'data': [
        'security/ir.model.access.csv',
        'security/data_update_rules.xml',
        'data/mail_templates_layout.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'wizard/data_update_send_views.xml',
        'views/data_update_change_views.xml',
        'views/data_update_views.xml',
        'views/data_update_campaign_views.xml',
        'views/res_partner_views.xml',
        'views/res_config_settings_views.xml',
        'views/data_update_menus.xml',
        'views/data_update_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_data_update/static/src/scss/data_update.scss',
            'myndaris_data_update/static/src/js/data_update.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
