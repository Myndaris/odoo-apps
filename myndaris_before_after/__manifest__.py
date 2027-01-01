{
    'name': "Before After Slider",
    'summary': "Before and after photo comparison slider for the website builder: one photo over the other with a handle to drag, or a gallery",
    'description': """
Website builder blocks to compare two photos of the same place with a sliding handle: renovations,
cleaning, gardening, beauty treatments, photo editing and much more. One big comparison, a gallery with
several of them or a small one next to a text. It works with the mouse, the finger and the keyboard.
""",
    'version': '20.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'views/snippets.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'myndaris_before_after/static/src/scss/before_after.scss',
            'myndaris_before_after/static/src/js/slider.js',
            'myndaris_before_after/static/src/js/before_after.js',
        ],
        'website.website_builder_assets': [
            'myndaris_before_after/static/src/website_builder/before_after_option_plugin.js',
            'myndaris_before_after/static/src/website_builder/before_after_option.xml',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
