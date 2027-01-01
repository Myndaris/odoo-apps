{
    'name': "QR Problem Report",
    'summary': "Report a fault by scanning a QR code: photo and text from the phone, no account or app, straight into Maintenance",
    'description': """
Print QR labels for machines, rooms, toilets, lifts or vehicles. Anybody who scans one can report a
problem from the phone, with photos, and Odoo creates a normal maintenance request for your team.
The person can follow the repair with a private link.
""",
    'version': '19.0.1.0.0',
    'category': 'Supply Chain/Maintenance',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['maintenance', 'website'],
    'data': [
        'security/ir.model.access.csv',
        'security/qr_report_rules.xml',
        'data/report_kind_data.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'report/label_reports.xml',
        'report/label_templates.xml',
        'views/problem_report_views.xml',
        'views/report_point_views.xml',
        'views/report_kind_views.xml',
        'views/maintenance_views.xml',
        'views/res_config_settings_views.xml',
        'views/issue_templates.xml',
        'wizard/create_points_views.xml',
        'wizard/print_labels_views.xml',
        'views/qr_report_menus.xml',
    ],
    'assets': {
        'myndaris_qr_report.assets_issue': [
            'myndaris_qr_report/static/src/css/issue_page.css',
            'myndaris_qr_report/static/src/js/issue_page.js',
        ],
        'web.assets_backend': [
            'myndaris_qr_report/static/src/css/backend.css',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'post_init_hook': '_prepare_scrap_stage',
    'installable': True,
    'application': False,
}
