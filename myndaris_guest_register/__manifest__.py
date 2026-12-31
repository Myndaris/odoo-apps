{
    'name': "Guest Register Spain",
    'summary': "Online guest registration for holiday homes and small hotels in Spain: private link, signature, deadlines and register book",
    'description': """
Traveller register (parte de viajeros) for holiday homes, rural houses, hostels and small hotels in
Spain, based on Royal Decree 933/2021. Guests fill in their data and sign on their phone with a
private link. The host completes the check-in, sees the 24-hour deadlines and prints or exports the
register book. The data is deleted automatically when the retention period ends.
""",
    'version': '19.0.1.0.0',
    'category': 'Services',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website', 'mail'],
    'data': [
        'security/guest_register_groups.xml',
        'security/ir.model.access.csv',
        'security/guest_register_rules.xml',
        'data/ir_sequence_data.xml',
        'data/guest_property_data.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'report/guest_register_reports.xml',
        'report/guest_entry_form_templates.xml',
        'report/guest_book_templates.xml',
        'wizard/guest_communicate_views.xml',
        'wizard/guest_book_views.xml',
        'views/guest_traveller_views.xml',
        'views/guest_communication_views.xml',
        'views/guest_stay_views.xml',
        'views/guest_property_views.xml',
        'views/guest_register_menus.xml',
        'views/guest_form_templates.xml',
    ],
    'assets': {
        'myndaris_guest_register.assets_guest_form': [
            ('include', 'web._assets_helpers'),
            ('include', 'web._assets_frontend_helpers'),
            'web/static/src/scss/pre_variables.scss',
            'web/static/lib/bootstrap/scss/_variables.scss',
            'web/static/lib/bootstrap/scss/_variables-dark.scss',
            'web/static/lib/bootstrap/scss/_maps.scss',
            ('include', 'web._assets_bootstrap_frontend'),
            'myndaris_guest_register/static/src/scss/guest_form.scss',
            'myndaris_guest_register/static/src/js/guest_form.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': True,
}
