{
    'name': "Resend to Non-Openers",
    'summary': "Resend a mass mailing, with another subject, only to the contacts who did not open it or did not click, by hand or automatically",
    'description': """
Sends an email campaign again, with another subject, only to the people who did not open it or did not click. It can be
done with a button or automatically after some days. It leaves out whoever has unsubscribed, answered or opened it in the
meantime, and shows the results of both mailings together.
""",
    'version': '18.0.1.0.0',
    'category': 'Marketing/Email Marketing',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['mass_mailing'],
    'data': [
        'security/ir.model.access.csv',
        'views/mailing_resend_templates.xml',
        'wizard/mailing_resend_views.xml',
        'views/mailing_mailing_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'uninstall_hook': 'uninstall_hook',
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
