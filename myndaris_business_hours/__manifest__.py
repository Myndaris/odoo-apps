{
    'name': "Opening Hours & Holidays",
    'summary': "Show if you are open now, your weekly hours and your closing dates on your website",
    'description': """
A block for the website editor that shows whether the business is open right now, the hours of the
week and the next closing dates, and a notice above the header before and during your holidays.
It reuses the working schedules of Odoo. No external service is loaded and visitors are not tracked.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['resource', 'website'],
    'data': [
        'views/resource_calendar_leaves_views.xml',
        'views/res_config_settings_views.xml',
        'views/website_templates.xml',
        'views/snippets.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_business_hours/static/src/scss/business_hours.scss',
            'myndaris_business_hours/static/src/js/business_hours.js',
            'myndaris_business_hours/static/src/js/closing_notices.js',
        ],
        'website.assets_inside_builder_iframe': [
            'myndaris_business_hours/static/src/js/business_hours.edit.js',
        ],
        'website.website_builder_assets': [
            'myndaris_business_hours/static/src/website_builder/business_hours_option_plugin.js',
            'myndaris_business_hours/static/src/website_builder/business_hours_option.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
