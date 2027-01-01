{
    'name': "PDF Print Checkup",
    'summary': "Find out why invoices and quotations print without design, blank or slowly: wkhtmltopdf, report.url, styles and paper checked in one click",
    'description': """
Invoices or quotations printed without design, without logo, blank, with an error or very slowly?
"Check my PDFs" runs real tests of the PDF engine (wkhtmltopdf or Paper Muncher), the address used to print (web.base.url
and report.url), the styles, images, fonts, paper format and server limits. It prints a real test PDF, explains
every problem in plain language and offers safe fixes that can be undone. It can also warn you, or stop the
e-mail, when a PDF for a customer comes out without its design. With Paper Muncher it checks that the PDF is
created, but the test of the styles and the warnings are only for wkhtmltopdf.
""",
    'version': '20.0.1.0.0',
    'category': 'Productivity',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['web', 'mail'],
    'data': [
        'security/ir.access.csv',
        'report/sample_report.xml',
        'views/pdf_change_views.xml',
        'views/pdf_incident_views.xml',
        'views/pdf_fix_views.xml',
        'views/pdf_checkup_views.xml',
    ],
    'assets': {
        'web.report_assets_common': [
            'myndaris_pdf_checkup/static/src/scss/report_marker.scss',
        ],
        'web.assets_backend': [
            'myndaris_pdf_checkup/static/src/scss/pdf_checkup.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
