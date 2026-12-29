{
    'name': "Contact Buttons WhatsApp",
    'summary': "Floating WhatsApp, phone and email buttons for your website, with opening hours",
    'description': """
Floating buttons on every page of the Odoo website to write on WhatsApp, call or send an email.
The message can mention the page or product being viewed, and the buttons can be hidden outside
opening hours. They are plain links: no external service is loaded and visitors are not tracked.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'views/contact_button_views.xml',
        'views/res_config_settings_views.xml',
        'views/website_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_contact_buttons/static/src/scss/contact_buttons.scss',
            'myndaris_contact_buttons/static/src/js/contact_buttons.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
