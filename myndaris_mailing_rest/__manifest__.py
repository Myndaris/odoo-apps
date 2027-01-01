{
    'name': "Mailing Rest Period",
    'summary': "Email frequency cap: no more than N mass mailings every X days per person, with exceptions and a later sending",
    'description': """
Stops people from receiving too many email campaigns. Choose how many marketing emails a person can receive every so many
days: whoever has reached the limit is left out of the next mailing, or receives it later. The mailing shows how many
people will be left out, and who they are, before it is sent.
""",
    'version': '18.0.1.0.0',
    'category': 'Marketing/Email Marketing',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['mass_mailing'],
    'data': [
        'security/ir.model.access.csv',
        'report/mailing_rest_person_views.xml',
        'report/mailing_frequency_views.xml',
        'views/mailing_mailing_views.xml',
        'views/mailing_list_views.xml',
        'views/mailing_trace_views.xml',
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
