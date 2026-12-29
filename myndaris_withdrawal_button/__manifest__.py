{
    'name': "Withdrawal Button",
    'summary': "Let online customers withdraw from a contract in two steps, with an email acknowledgement",
    'description': """
Adds a "Withdraw from contract here" function to the Odoo online shop: a link in the website footer
and in the customer portal, a two-step form, an acknowledgement of receipt by email with date and
time, and a list of withdrawal requests for the team.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/withdrawal_security.xml',
        'data/ir_sequence_data.xml',
        'data/mail_template_data.xml',
        'views/withdrawal_request_views.xml',
        'views/sale_order_views.xml',
        'views/res_config_settings_views.xml',
        'views/portal_templates.xml',
        'views/withdrawal_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_withdrawal_button/static/src/scss/withdrawal.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
