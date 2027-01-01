{
    'name': "Automatic Email Control",
    'summary': "See and stop the automatic emails Odoo sends to customers and colleagues, pause them all and log what was stopped",
    'description': """
One panel with every email that Odoo sends on its own: order confirmation, delivery confirmation, "you have been
assigned", activities, reminders, stage templates and follower notifications. Each one has a switch, says who receives it
and when. The emails to customers can be paused until a date during migrations and tests.
""",
    'version': '19.0.1.0.0',
    'category': 'Productivity/Discuss',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['mail'],
    'data': [
        'security/ir.model.access.csv',
        'security/email_control_security.xml',
        'data/email_rule_data.xml',
        'views/email_rule_views.xml',
        'views/email_stopped_views.xml',
        'views/email_pause_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_email_control/static/src/email_control/**/*',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
