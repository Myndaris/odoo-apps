{
    'name': "Vehicle Rental Desk",
    'summary': "Car rental, van and motorbike rental: planning, rates, contract signed on screen, "
               "check-out and return with photos, deposit and invoice",
    'description': """
Front desk for companies that rent cars, vans or motorbikes, on top of the Fleet app: bookings with a
planning by vehicle and availability check, rates per day and per week with included kilometres,
seasons and extras, drivers with their licence, deposit, check-out and return with odometer, fuel,
photos and damages, rental contract in PDF signed on the screen, extra charges on return and invoice.
For Spain it also keeps the register of Royal Decree 933/2021, with a warning before each deadline.
""",
    'version': '19.0.1.0.0',
    'category': 'Services/Vehicle Rental',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['fleet', 'account'],
    'data': [
        'security/rental_groups.xml',
        'security/ir.model.access.csv',
        'security/rental_rules.xml',
        'data/ir_sequence_data.xml',
        'data/product_data.xml',
        'data/rental_data.xml',
        'report/rental_terms_templates.xml',
        'report/rental_contract_templates.xml',
        'report/rental_reports.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'wizard/rental_register_export_views.xml',
        'views/rental_vehicle_views.xml',
        'views/rental_register_views.xml',
        'views/rental_booking_views.xml',
        'views/rental_step_views.xml',
        'views/rental_config_views.xml',
        'views/account_move_views.xml',
        'views/res_config_settings_views.xml',
        'views/rental_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_vehicle_rental/static/src/photos/*',
            'myndaris_vehicle_rental/static/src/planning/*',
            'myndaris_vehicle_rental/static/src/scss/rental.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': True,
}
