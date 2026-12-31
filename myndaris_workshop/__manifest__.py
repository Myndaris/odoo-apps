{
    'name': "Auto Workshop Desk",
    'summary': "Car and motorbike repair shop: vehicle reception with photos, job orders, estimates "
               "accepted online, deposit receipt, warranty and reminders",
    'description': """
Reception desk for car and motorbike workshops (garages): vehicles with plate, VIN and history, job
orders on a kanban board, reception with odometer, fuel, photos and signature, deposit receipt in
PDF, estimates that the customer accepts online, mechanics and time, "your vehicle is ready" email,
invoice, warranty dates, and inspection and service reminders with consent.
""",
    'version': '19.0.1.0.0',
    'category': 'Services/Workshop',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['sale_management'],
    'data': [
        'security/workshop_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/workshop_stage_data.xml',
        'data/workshop_make_data.xml',
        'data/product_data.xml',
        'data/workshop_service_data.xml',
        'report/workshop_receipt_templates.xml',
        'report/workshop_receipt_reports.xml',
        'report/sale_report_templates.xml',
        'report/account_report_templates.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'views/workshop_config_views.xml',
        'views/workshop_vehicle_views.xml',
        'views/workshop_task_views.xml',
        'views/workshop_order_views.xml',
        'views/sale_order_views.xml',
        'views/res_partner_views.xml',
        'views/res_config_settings_views.xml',
        'views/portal_templates.xml',
        'views/workshop_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_workshop/static/src/photos/*',
            'myndaris_workshop/static/src/scss/workshop.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': True,
}
