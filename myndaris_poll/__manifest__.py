{
    'name': "Website Poll Block",
    'summary': "One-question polls for your website: vote, live results with bars, own page and embed code",
    'description': """
A block for the website editor with quick one-question polls: one or several answers, optional
pictures, opening and closing dates and live results with animated bars. Every poll also has its own
page and can be shown on other websites. No external service is loaded and visitors are not tracked.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'security/poll_security.xml',
        'data/ir_config_parameter_data.xml',
        'views/poll_vote_views.xml',
        'views/poll_views.xml',
        'views/res_config_settings_views.xml',
        'views/poll_templates.xml',
        'views/snippets.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_poll/static/src/scss/poll.scss',
            'myndaris_poll/static/src/js/poll_widget.js',
            'myndaris_poll/static/src/js/poll.js',
        ],
        'website.assets_inside_builder_iframe': [
            'myndaris_poll/static/src/js/poll.edit.js',
        ],
        'website.website_builder_assets': [
            'myndaris_poll/static/src/website_builder/poll_option_plugin.js',
            'myndaris_poll/static/src/website_builder/poll_option.xml',
        ],
        'myndaris_poll.assets_embed': [
            'web/static/src/module_loader.js',
            'myndaris_poll/static/src/js/poll_widget.js',
            'myndaris_poll/static/src/js/poll_embed.js',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
