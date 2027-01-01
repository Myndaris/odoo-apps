{
    'name': "Form Inbox & Auto Reply",
    'summary': "Inbox for website contact form messages, with automatic reply to the visitor, team alerts and Excel export",
    'description': """
Keeps a copy of every message sent with the forms of the Odoo website in one inbox, whatever the
form does (send an e-mail, create an opportunity...). Answer from the message, notify your team,
export to Excel and send an automatic reply to the visitor in their language.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website', 'mail'],
    'data': [
        'security/form_inbox_groups.xml',
        'security/ir.model.access.csv',
        'security/form_inbox_rules.xml',
        'data/ir_sequence_data.xml',
        'data/form_inbox_reply_data.xml',
        'views/form_inbox_templates.xml',
        'wizard/form_inbox_answer_views.xml',
        'views/form_inbox_message_views.xml',
        'views/form_inbox_form_views.xml',
        'views/form_inbox_reply_views.xml',
        'views/res_config_settings_views.xml',
        'views/form_inbox_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_form_inbox/static/src/answer/form_inbox_answer.scss',
            'myndaris_form_inbox/static/src/badge/form_inbox_badge.js',
            'myndaris_form_inbox/static/src/badge/form_inbox_badge.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
}
