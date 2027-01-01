{
    'name': "Testimonial Collector",
    'summary': "Ask your customers for testimonials with a private link, review them and show them on your website",
    'description': """
Customer testimonials for the Odoo website: ask for them by email from a contact, an order, an invoice or a
project, review what arrives and show it on the page /testimonials and in a block with five designs. With the label
"Verified customer", the average rating, the answers of the company and a text that explains how the testimonials
are checked.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website', 'mail'],
    'data': [
        'security/testimonial_groups.xml',
        'security/ir.model.access.csv',
        'security/testimonial_security.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'data/website_menu_data.xml',
        'wizard/testimonial_ask_views.xml',
        'wizard/testimonial_hide_views.xml',
        'views/testimonial_views.xml',
        'views/testimonial_request_views.xml',
        'views/testimonial_tag_views.xml',
        'views/testimonial_menus.xml',
        'views/res_partner_views.xml',
        'views/res_config_settings_views.xml',
        'views/testimonial_templates.xml',
        'views/testimonial_form_templates.xml',
        'views/snippets.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'myndaris_testimonials/static/src/scss/testimonials_backend.scss',
        ],
        'web.assets_frontend': [
            'myndaris_testimonials/static/src/scss/testimonials.scss',
            'myndaris_testimonials/static/src/js/testimonial_list.js',
            'myndaris_testimonials/static/src/js/testimonial_form.js',
            'myndaris_testimonials/static/src/js/testimonials_start.js',
        ],
        'website.assets_inside_builder_iframe': [
            'myndaris_testimonials/static/src/js/testimonials_start.edit.js',
        ],
        'website.website_builder_assets': [
            'myndaris_testimonials/static/src/website_builder/testimonials_option_plugin.js',
            'myndaris_testimonials/static/src/website_builder/testimonials_option.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
