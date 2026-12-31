{
    'name': "Cookie Consent Banner",
    'summary': "Cookie banner by category that blocks trackers and embedded content until the visitor accepts",
    'description': """
Cookie banner for the Odoo website with four categories: necessary, preferences, statistics and
marketing. Google Analytics, Tag Manager, the custom tracking code and the content of other websites wait until the
visitor accepts their category. It includes Google Consent Mode v2, an anonymous record of consents and
a link to change the choice at any time. No external service is used.
""",
    'version': '20.0.1.1.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'data': [
        'security/ir.access.csv',
        'data/cookie_service_data.xml',
        'views/cookie_service_views.xml',
        'views/cookie_consent_views.xml',
        'views/website_views.xml',
        'views/res_config_settings_views.xml',
        'views/website_templates.xml',
    ],
    'assets': {
        'web.assets_frontend_minimal': [
            'myndaris_cookie_consent/static/src/js/consent_banner.js',
        ],
        'web.assets_frontend_lazy': [
            # Already loaded with the minimal bundle.
            ('remove', 'myndaris_cookie_consent/static/src/js/consent_banner.js'),
        ],
        'web.assets_frontend': [
            'myndaris_cookie_consent/static/src/scss/consent.scss',
            'myndaris_cookie_consent/static/src/js/cookie_patch.js',
            'myndaris_cookie_consent/static/src/js/background_video_patch.js',
            'myndaris_cookie_consent/static/src/js/media_video_patch.js',
        ],
    },
    'installable': True,
    'application': False,
}
