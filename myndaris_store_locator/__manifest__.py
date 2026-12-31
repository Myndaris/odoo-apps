{
    'name': "Privacy Store Locator",
    'summary': "Store finder with map, search, near me and opening hours. OpenStreetMap: no Google, no API key",
    'description': """
Store locator for the Odoo website: a page with the list of your shops or dealers and a map, search by
name, city or postcode, filters by service, the nearest stores first, opening hours, directions and one
page per store with structured data for local SEO. The map uses OpenStreetMap, needs no key and is only
loaded when the visitor accepts it.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'security/store_security.xml',
        'data/website_menu_data.xml',
        'wizard/store_import_views.xml',
        'views/store_views.xml',
        'views/store_service_views.xml',
        'views/res_config_settings_views.xml',
        'views/website_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_store_locator/static/src/js/leaflet_map.js',
            'myndaris_store_locator/static/src/js/store_locator.js',
            'myndaris_store_locator/static/src/js/store_locator_start.js',
            'myndaris_store_locator/static/src/scss/leaflet_map.scss',
            'myndaris_store_locator/static/src/scss/store_locator.scss',
        ],
        'web.assets_backend': [
            'myndaris_store_locator/static/src/js/leaflet_map.js',
            'myndaris_store_locator/static/src/js/position_picker.js',
            'myndaris_store_locator/static/src/scss/leaflet_map.scss',
            'myndaris_store_locator/static/src/scss/position_picker.scss',
            'myndaris_store_locator/static/src/xml/position_picker.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
