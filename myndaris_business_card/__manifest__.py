{
    'name': "Digital Business Card",
    'summary': "Digital business cards for your team with QR code, vCard to save the contact, four designs and printable name badges",
    'description': """
A public page for each person of the team, at /card/their-name, with photo, job, buttons to call, write and
open the map, social profiles and a button that saves the contact in the phone. Four designs with the colors
of the company, QR codes in PNG and SVG, and PDF sheets with name badges and paper business cards. Cards are
hidden from search engines by default and are switched off when somebody leaves the company.
""",
    'version': '18.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/business_card_groups.xml',
        'security/ir.model.access.csv',
        'security/business_card_rules.xml',
        'data/ir_cron_data.xml',
        'report/business_card_reports.xml',
        'report/business_card_report_templates.xml',
        'wizard/business_card_create_views.xml',
        'views/business_card_stat_views.xml',
        'views/business_card_views.xml',
        'views/business_card_icons.xml',
        'views/business_card_templates.xml',
        'views/res_config_settings_views.xml',
        'views/business_card_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_business_card/static/src/preview/business_card_preview.js',
            'myndaris_business_card/static/src/preview/business_card_preview.xml',
            'myndaris_business_card/static/src/preview/business_card_preview.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
