{
    'name': "Food Safety Log",
    'summary': "HACCP records for restaurants and food shops: temperature log, cleaning schedule, goods reception, allergens and monthly PDF",
    'description': """
Digital food hygiene records for bars, restaurants, butchers, bakeries and caterers, in place of
paper sheets: temperatures of fridges and freezers from the phone, cleaning plan, goods reception,
incidents with their corrective action, the 14 allergens of each dish with a public page and a QR
code, and a monthly PDF for inspections.
""",
    'version': '18.0.1.0.0',
    'category': 'Industries',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['mail', 'product', 'website'],
    'data': [
        'security/food_groups.xml',
        'security/ir.model.access.csv',
        'security/food_rules.xml',
        'data/food_allergen_data.xml',
        'data/food_plan_data.xml',
        'data/food_system_data.xml',
        'report/food_report_templates.xml',
        'report/food_allergen_templates.xml',
        'report/food_report_actions.xml',
        'views/food_correction_views.xml',
        'views/food_incident_views.xml',
        'views/food_reading_views.xml',
        'views/food_cleaning_views.xml',
        'views/food_reception_views.xml',
        'views/food_equipment_views.xml',
        'views/food_task_views.xml',
        'views/food_site_views.xml',
        'views/food_dish_views.xml',
        'wizard/food_report_views.xml',
        'views/food_menus.xml',
        'views/allergen_page_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_food_safety/static/src/board/*',
        ],
        'web.assets_backend_lazy': [
            'myndaris_food_safety/static/src/graph/*',
        ],
        'web.assets_frontend': [
            'myndaris_food_safety/static/src/public/*',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'application': True,
}
