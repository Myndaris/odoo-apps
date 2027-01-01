"""The tests of the checkup. Each one leaves its results in plain language, and the figures for the technical summary."""
import platform
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from odoo import release
from odoo.http.router import db_list
from odoo.tools import config, parse_version

from .address import TestedAddress, ask, describe_address
from .engine import find_engine, get_engine_error, listen_to_engine
from .parameters import get_parameter
from .pdf_content import MARKER_CLASS, STYLE_BUNDLE, read_pdf

SAMPLE_REPORT = 'myndaris_pdf_checkup.report_sample'
TEST_IMAGE = '/myndaris_pdf_checkup/static/src/img/test_image.png'
TEST_IMAGE_SIZE = (367, 89)
RECOMMENDED_VERSION = '0.12.6'
SLOW_SECONDS = 10
VERY_SLOW_SECONDS = 30
HEAVY_LOGO = 1024 ** 2
MIN_MEMORY = 1024 ** 3
MIN_FREE_DISK = 200 * 1024 ** 2
DEFAULT_PRINT_DELAY = 1000  # milliseconds
LETTER_COUNTRIES = {'BZ', 'CA', 'CL', 'CO', 'CR', 'GT', 'MX', 'NI', 'PA', 'PH', 'PR', 'SV', 'US', 'VE'}
# Languages whose fonts are missing in many servers, and the package that brings them
LANGUAGE_FONTS = {
    'zh': "fonts-noto-cjk", 'ja': "fonts-noto-cjk", 'ko': "fonts-noto-cjk",
    'th': "fonts-noto-core", 'hi': "fonts-noto-core", 'he': "fonts-noto-core",
}
STATES = ('error', 'warning', 'info', 'ok')


class Printed:
    """Result of printing a document: what the PDF has inside, or the error that Odoo gives."""

    def __init__(self, content=b'', error='', error_type='', messages=(), seconds=0.0):
        self.content = content
        self.error = error
        self.error_type = error_type
        self.engine_error = get_engine_error([*messages, error])
        self.seconds = seconds
        self.pdf = None
        if content and not error:
            try:
                self.pdf = read_pdf(content)
            except Exception as problem:  # noqa: BLE001 - a broken PDF fails in many different ways
                self.error_type = type(problem).__name__
                self.error = f"{self.error_type}: {problem}"

    @property
    def is_right(self):
        return bool(self.pdf) and not self.pdf.is_blank and not self.pdf.without_styles


class PdfChecks:

    def __init__(self, checkup):
        self.checkup = checkup
        self.env = checkup.env
        self.company = checkup.env.company
        self.results = []
        self.facts = {}
        self.engine_ready = False
        self.engine_version = ''
        self.address = ''
        self.address_tested = True
        self.styles_tested = True
        self.address_problem = ''
        self.address_detail = ''
        self.good_address = ''  # another address of the server that prints well, if the current one does not
        self.sample = None
        self.fixed_sample = None

    def run(self):
        self.check_engine()
        self.check_address()
        if self.engine_ready:
            self.check_sample()
        self.explain_address()
        if self.engine_ready:
            self.explain_sample()
            self.check_document()
        self.check_layout()
        self.check_paper()
        self.check_languages()
        self.check_server()
        self.results.sort(key=lambda result: STATES.index(result['state']))
        return self.results

    def add(self, code, state, name, message, steps=(), detail='', fix='', value=''):
        self.results.append({
            'code': code,
            'state': state,
            'name': name,
            'message': message,
            'steps': steps,
            'detail': detail,
            'fix_code': fix or False,
            'fix_value': value,
        })

    # ------------------------------------------------------------------
    # PDF engine
    # ------------------------------------------------------------------

    def get_engine_name(self):
        Report = self.env['ir.actions.report']
        return Report._get_pdf_engine(Report._get_report(SAMPLE_REPORT))

    def get_engine_state(self, name):
        return self.env['ir.actions.report'].get_pdf_engine_state(name)

    def check_engine(self):
        name = self.get_engine_name()
        state = self.get_engine_state(name)
        engine = find_engine(name)
        self.facts['PDF engine'] = ', '.join(filter(None, [
            f"{name} {engine.version if engine else '(not found)'}",
            engine and not engine.is_complete and "without patched Qt",
            f"state {state}",
        ]))
        self.engine_version = f"{name} {engine.version}" if engine else self.env._("Not found")
        self.engine_ready = bool(engine) and state in ('ok', 'upgrade')
        # Paper Muncher asks Odoo for the files without going through its address, and the mark is only for wkhtmltopdf.
        self.styles_tested = name == 'wkhtmltopdf'
        # With a single worker, it is busy with this checkup and cannot answer.
        self.address_tested = self.styles_tested and state != 'workers'
        if state == 'install' and engine:
            self.add(
                'engine', 'error', self.env._("Restart Odoo to use the PDF engine"),
                self.env._(
                    "%(engine)s is installed now, but Odoo only looks for it when it starts, and it was not there yet. "
                    "Until Odoo starts again, no PDF can be printed.",
                    engine=name,
                ),
                [
                    self.env._("Restart the Odoo service (or its container)."),
                    self.env._("Come back to this page and check again."),
                ],
            )
        elif state == 'install':
            self.add(
                'engine', 'error', self.env._("The PDF engine is not installed"),
                self.env._(
                    "Odoo needs a program called %(engine)s to create PDF files, and this server does not have it. "
                    "Without it, invoices and quotations cannot be printed or sent.",
                    engine=name,
                ),
                [
                    self.env._("Ask the person who manages the server to install the version of %(engine)s that Odoo recommends.", engine=name),
                    self.env._("In Docker, use the official Odoo image: it already includes the engine."),
                    self.env._("Restart Odoo and check again."),
                ],
            )
        elif state == 'workers':
            self.add(
                'engine', 'error', self.env._("Odoo has a single worker and PDFs need two"),
                self.env._(
                    "While Odoo prints, the PDF engine asks Odoo itself for the styles and images. With only one worker "
                    "nobody can answer, so Odoo refuses to print.",
                ),
                [
                    self.env._("In the configuration file of Odoo, set workers to 2 or more (or to 0 in a small server)."),
                    self.env._("Restart Odoo and check again."),
                ],
            )
        elif state == 'broken' or not engine:
            self.add(
                'engine', 'error', self.env._("The PDF engine does not work"),
                self.env._(
                    "The program that creates PDF files (%(engine)s) is in the server, but it does not start. It is usually "
                    "a build for another system or a missing library.",
                    engine=name,
                ),
                [
                    self.env._(
                        "Ask the person who manages the server to run \"%(engine)s --version\" with the same user as Odoo: "
                        "the answer says what is missing.",
                        engine=name,
                    ),
                    self.env._("Install the build made for the operating system of the server."),
                    self.env._("Restart Odoo and check again."),
                ],
            )
        elif not engine.is_complete:
            self.add(
                'engine', 'error', self.env._("The PDF engine is an incomplete build"),
                self.env._(
                    "%(engine)s %(version)s is installed without the \"patched Qt\" that Odoo needs. The header with the logo "
                    "and the footer with the page number are missing, and several documents cannot be printed together.",
                    engine=name, version=engine.version,
                ),
                [
                    self.env._("It usually comes from the package manager of the system. Uninstall that one."),
                    self.env._(
                        "Install %(engine)s %(version)s \"with patched Qt\", from its official packages.",
                        engine=name, version=RECOMMENDED_VERSION,
                    ),
                    self.env._("Restart Odoo and check again."),
                ],
            )
        elif name == 'wkhtmltopdf' and parse_version(engine.version) < parse_version(RECOMMENDED_VERSION):
            self.add(
                'engine', 'warning', self.env._("The PDF engine is old"),
                self.env._(
                    "The server has %(engine)s %(version)s and Odoo recommends %(recommended)s. Old versions misplace the "
                    "headers and fail with secure addresses (https).",
                    engine=name, version=engine.version, recommended=RECOMMENDED_VERSION,
                ),
                [self.env._("Ask the person who manages the server to update it, restart Odoo and check again.")],
            )
        else:
            self.add(
                'engine', 'ok', self.env._("The PDF engine is installed"),
                self.env._("%(engine)s %(version)s, a version that Odoo supports.", engine=name, version=engine.version),
            )

    # ------------------------------------------------------------------
    # Address used to print
    # ------------------------------------------------------------------

    def check_address(self):
        Report = self.env['ir.actions.report']
        self.address = Report._get_report_url(layout=Report._get_layout()) or ''
        if self.address_tested:
            self.address_problem, self.address_detail = self.test_address(self.address)
        origin = 'report.url' if get_parameter(self.env, 'report.url') else 'web.base.url'
        self.facts['Address to print'] = f"{origin}: {describe_address(self.address)}"
        answer = f"{self.address_problem or 'ok'} {self.address_detail}".strip()
        self.facts['Answer of the address'] = answer if self.address_tested else 'not tested'
        self.facts['web.base.url.freeze'] = 'yes' if get_parameter(self.env, 'web.base.url.freeze') else 'no'

    def test_address(self, address):
        """Return what is wrong in the address, if anything, and its detail.

        It asks for a plain file first, and then for the style sheet: that way we know which of the two fails.
        """
        answer = ask(address, TEST_IMAGE)
        if answer.code != 'ok':
            return answer.code, answer.detail
        if not answer.content.startswith(b'\x89PNG'):
            return 'other_page', ''
        styles = ask(address, self.get_style_url())
        if styles.code == 'timeout':
            return 'timeout', ''
        text = styles.content.decode(errors='replace')
        if 'CSS error message' in text:
            return 'style_error', ''
        if MARKER_CLASS in text:
            return '', ''
        if styles.code != 'ok' and len(db_list(True, urlsplit(address).hostname)) != 1:
            return 'databases', ''
        return 'styles_missing', styles.detail

    def get_style_url(self):
        links = self.env['ir.qweb']._get_asset_links(STYLE_BUNDLE, css=True, js=False, autoprefix=True)
        return next(link for link in links if STYLE_BUNDLE in link)

    def get_other_addresses(self):
        """Other addresses of this same server, from its own configuration."""
        interface = config['http_interface'] or ''
        if interface in ('', '0.0.0.0', '::'):
            interface = '127.0.0.1'
        addresses = [f"http://{interface}:{config['http_port']}", f"http://localhost:{config['http_port']}"]
        if get_parameter(self.env, 'report.url'):
            addresses.insert(0, get_parameter(self.env, 'web.base.url'))
        current = self.address.rstrip('/')
        return [address for address in dict.fromkeys(addresses) if address and address.rstrip('/') != current]

    def explain_address(self):
        if not self.address_tested:
            return
        problem = self.address_problem
        if not problem or (problem != 'style_error' and self.sample and self.sample.is_right):
            self.add(
                'address', 'ok', self.env._("Odoo reaches its own address"),
                self.env._("The styles and images are downloaded from %s without problems.", self.address),
            )
            self.explain_changing_address()
            if problem == 'databases':
                self.add(
                    'databases', 'warning', self.env._("Emails sent in the background can go without design"),
                    self.env._(
                        "When you press Print everything works. But Odoo also prints by itself (invoices and emails that go out "
                        "later), and then it does not say which database it wants: several of them answer at %s.",
                        self.address,
                    ),
                    [
                        self.env._("In the configuration file of Odoo, set dbfilter so that this address leads to a single database."),
                        self.env._("Restart Odoo and check again."),
                    ],
                )
        elif problem == 'styles_missing':
            self.add(
                'styles', 'error', self.env._("The style files are damaged or missing"),
                self.env._(
                    "Odoo answers, but it cannot give the style sheet of the documents. It happens when a database is copied "
                    "or restored without its folder of files (filestore), or when somebody cleans that folder.",
                ),
                [
                    self.env._("Rebuild the style files with the button: Odoo creates them again and nothing of yours is lost."),
                    self.env._("If photos or old attachments are missing too, restore the filestore from the backup."),
                ],
                fix='assets',
            )
        elif problem == 'style_error':
            self.add(
                'styles', 'error', self.env._("The style sheet has a mistake"),
                self.env._(
                    "Odoo cannot prepare the styles of the documents because one of the installed apps, or a style added by "
                    "hand, has a mistake. The PDF files come out with old styles or without them.",
                ),
                [
                    self.env._("Think of what was installed or changed last (an app, a theme, a style) and undo it."),
                    self.env._("Then rebuild the style files with the button and check again."),
                ],
                fix='assets',
            )
        elif problem == 'databases':
            self.add(
                'address', 'error', self.env._("Odoo does not know which database to use"),
                self.env._(
                    "Several databases answer at %s, and the PDF engine does not say which one it wants. Odoo does not give "
                    "it the styles, and the PDF files come out without design.",
                    self.address,
                ),
                [
                    self.env._("In the configuration file of Odoo, set dbfilter so that this address leads to a single database."),
                    self.env._("Restart Odoo and check again."),
                ],
            )
        else:
            name, reason = self.describe_problem(problem)
            self.add(
                'address', 'error', name,
                self.env._(
                    "To print, Odoo downloads the styles, the fonts and the images of the PDF from %(address)s. %(reason)s",
                    address=self.address or '""', reason=reason,
                ),
                self.get_address_steps(),
                fix='report_url' if self.good_address else '',
                value=self.good_address,
            )

    def explain_changing_address(self):
        if get_parameter(self.env, 'report.url') or get_parameter(self.env, 'web.base.url.freeze'):
            return
        self.add(
            'freeze', 'info', self.env._("The address can change by itself"),
            self.env._(
                "Each time an administrator signs in, Odoo saves the address of the browser as its own. If one day somebody "
                "signs in from a different one, the PDF files can lose their design and the links of the emails can fail.",
            ),
            [self.env._("If %s is the right address, keep it fixed with the button.", get_parameter(self.env, 'web.base.url'))],
            fix='freeze',
        )

    def describe_problem(self, problem):
        usual = self.env._("It is usual in Docker, behind a proxy (Nginx, Apache, Traefik) or after moving the server.")
        return {
            'incomplete': (
                self.env._("The address of Odoo is incomplete"),
                self.env._("A complete address starts with http:// or https://."),
            ),
            'unknown': (
                self.env._("Odoo cannot find its own address"),
                self.env._("The server does not know where that is, even if your browser does.") + ' ' + usual,
            ),
            'refused': (
                self.env._("Nobody answers at the address of Odoo"),
                self.env._("From inside the server nobody answers there, even if your browser opens it.") + ' ' + usual,
            ),
            'timeout': (
                self.env._("The address of Odoo does not answer in time"),
                self.env._(
                    "From inside the server that address does not answer: many firewalls do not let a server call its own "
                    "public address. Each PDF takes minutes, and it comes out without design.",
                ),
            ),
            'certificate': (
                self.env._("The security certificate of the address is not valid"),
                self.env._("The server does not trust its certificate (expired, incomplete or self-made) and downloads nothing."),
            ),
            'elsewhere': (
                self.env._("The address of Odoo sends to another place"),
                self.env._("It redirects to a different address, and the PDF engine does not find the files there."),
            ),
            'other_page': (
                self.env._("Another program answers at the address of Odoo"),
                self.env._("What answers there is not this Odoo: it may be a sign-in page, a maintenance page or another server."),
            ),
            'status': (
                self.env._("The address of Odoo answers with an error"),
                self.env._("It gives error %s instead of the files: it may ask for a password or lead to the wrong place.", self.address_detail),
            ),
            'failed': (
                self.env._("The address of Odoo does not work"),
                self.env._("The connection fails (%s).", self.address_detail),
            ),
        }[problem]

    def get_address_steps(self):
        if self.good_address:
            return [
                self.env._("We printed the test PDF through %s, another address of this same server, and it came out right.", self.good_address),
                self.env._("Press the button to print always through it. Your users and customers keep using the usual address."),
            ]
        return [
            self.env._(
                "Ask the person who manages the server at which address Odoo answers from the server itself. It is usually "
                "http://127.0.0.1:8069 or, in Docker, the name of the container and its port.",
            ),
            self.env._(
                "With the developer mode on, go to Settings > Technical > System Parameters and create \"report.url\" with "
                "that address.",
            ),
            self.env._("Come back to this page and check again."),
        ]

    # ------------------------------------------------------------------
    # Test PDF
    # ------------------------------------------------------------------

    def print_pdf(self, report_ref, record, address=''):
        context = {
            'myndaris_pdf_checkup': True,
            'report_pdf_no_attachment': True,
            'force_report_rendering': True,
        }
        if address:
            context['myndaris_pdf_address'] = TestedAddress(address)
        Report = self.env['ir.actions.report'].with_context(**context)
        content, error, error_type = b'', '', ''
        start = time.monotonic()
        with listen_to_engine() as messages:
            try:
                with self.env.cr.savepoint():
                    content = Report._render_qweb_pdf(report_ref, record.ids)[0]
            except Exception as problem:  # noqa: BLE001 - any mistake of a report has to be explained, not to stop the checkup
                self.env.invalidate_all()
                error_type = type(problem.__cause__ or problem).__name__  # the templates wrap the original one
                error = str(problem) or error_type
        return Printed(content, error, error_type, messages, time.monotonic() - start)

    def check_sample(self):
        """Print the test PDF as Odoo does now and, if it comes out without design, through its other addresses."""
        if self.address_problem != 'timeout':
            self.sample = self.print_pdf(SAMPLE_REPORT, self.checkup)
            if (
                self.sample.is_right or self.sample.error or not self.address_tested
                or self.address_problem in ('styles_missing', 'style_error')
            ):
                return
        for address in self.get_other_addresses():
            if self.test_address(address)[0]:
                continue
            printed = self.print_pdf(SAMPLE_REPORT, self.checkup, address=address)
            if printed.is_right:
                self.fixed_sample, self.good_address = printed, address
                return

    def explain_sample(self):
        printed = self.sample
        self.facts['Test PDF'] = self.describe_printed(printed) if printed else "not printed, the address does not answer in time"
        if self.fixed_sample:
            self.facts['Test PDF through another address'] = self.describe_printed(self.fixed_sample)
        if not printed:
            self.add(
                'sample', 'warning', self.env._("The test PDF was not printed with the current address"),
                self.env._("As the address does not answer, it would keep Odoo busy for minutes. Solve the address first."),
            )
        elif printed.error:
            self.explain_error(printed)
        elif printed.pdf.is_blank:
            self.add(
                'sample', 'error', self.env._("The test PDF comes out blank"),
                self.env._(
                    "The PDF engine creates the file, but there is nothing in it. It usually means that the engine is "
                    "damaged or that the server has no memory left.",
                ),
                [self.env._("Ask the person who manages the server to install the PDF engine again and to look at the free memory.")],
                detail=printed.engine_error,
            )
        elif printed.pdf.without_styles:
            self.explain_missing_design(printed)
        else:
            self.explain_right_sample(printed)

    def explain_error(self, printed):
        if printed.engine_error == 'error code: -11':
            message = self.env._("The PDF engine stopped halfway, usually because the memory limit of Odoo is too low for it.")
            steps = [self.env._("In the configuration file of Odoo, raise limit_memory_hard (2.5 GB or more) and restart Odoo.")]
        else:
            message = self.env._("Odoo gave an error while it was printing, so your invoices and quotations probably fail too.")
            steps = [
                self.env._("If the document layout was changed or an app was installed lately, undo it and check again."),
                self.env._("If not, send this detail and the technical summary to the person who manages the server."),
            ]
        self.add('sample', 'error', self.env._("The test PDF could not be printed"), message, steps, detail=printed.error[-600:])

    def explain_missing_design(self, printed):
        name = self.env._("The test PDF comes out without design")
        if self.address_problem:
            self.add('sample', 'error', name, self.env._(
                "This is what your customers receive now: the text is there, but not the columns, the colors or the font of "
                "your company. It is the result of the problem with the address or the styles.",
            ), detail=printed.engine_error)
        elif self.good_address:
            self.add('sample', 'error', name, self.env._(
                "%s answers, but the PDF engine does not manage to use it: it is an old program that does not understand some "
                "secure addresses (https).",
                self.address,
            ), self.get_address_steps(), detail=printed.engine_error, fix='report_url', value=self.good_address)
        else:
            self.add('sample', 'error', name, self.env._(
                "%s answers, but the PDF engine does not manage to download the styles from it.", self.address,
            ), [
                self.env._("Send the technical summary to the person who manages the server: it says what the PDF engine complains about."),
            ], detail=printed.engine_error)

    def explain_right_sample(self, printed):
        pdf = printed.pdf
        if not self.styles_tested:
            self.add('sample', 'info', self.env._("The test PDF is created: look at it"), self.env._(
                "With the engine you use (%s), this checkup cannot know if the styles, the images and the font are in the PDF.",
                self.get_engine_name(),
            ), [self.env._("Look at the test PDF on this page: it must have colors, columns, your font and a drawing.")])
            self.explain_speed(printed.seconds)
            return
        self.add('sample', 'ok', self.env._("The test PDF comes out right"), self.env._(
            "With its styles. Pages: %(pages)s. Size: %(size)s KB. Paper: %(width)s × %(height)s mm.",
            pages=pdf.pages, size=max(1, round(pdf.size / 1024)), width=pdf.width, height=pdf.height,
        ))
        if TEST_IMAGE_SIZE in pdf.images:
            self.add('images', 'ok', self.env._("Images reach the PDF"), self.env._("The test image is inside the file."))
        else:
            self.add('images', 'error', self.env._("Images do not reach the PDF"), self.env._(
                "The styles do, but the test image is not in the file. Photos, QR codes and signatures can be missing in your documents.",
            ), [
                self.env._("Something blocks the images (a proxy, a cache or a security filter): send the technical summary to the person who manages the server."),
            ], detail=printed.engine_error)
        self.explain_font(pdf)
        self.explain_speed(printed.seconds)

    def explain_font(self, pdf):
        def simplify(name):
            return ''.join(char for char in name.lower() if char.isalnum())

        font = self.company.font or 'Lato'
        label = font.replace('_', ' ')
        if any(simplify(font) in simplify(name) for name in pdf.fonts):
            self.add('font', 'ok', self.env._("Your font is used"), self.env._("%s, the font of your document layout.", label))
        else:
            self.add(
                'font', 'warning', self.env._("Your font is replaced by another one"),
                self.env._(
                    "Your document layout uses %(font)s, but the test PDF came out with: %(used)s.",
                    font=label, used=', '.join(sorted(pdf.fonts)) or '-',
                ),
                [
                    self.env._("Rebuild the style files with the button and check again."),
                    self.env._("If it is still the same, something blocks the font files: tell the person who manages the server."),
                ],
                fix='assets',
            )

    def explain_speed(self, seconds):
        limit = config['limit_time_real']
        if seconds >= SLOW_SECONDS:
            self.add(
                'speed', 'error' if seconds >= VERY_SLOW_SECONDS else 'warning', self.env._("Printing is slow"),
                self.env._("A page as simple as the test one took %s seconds. A normal server needs two or three.", round(seconds)),
                [
                    self.env._("If the address of Odoo goes out to the internet and comes back, print through an address of the server itself."),
                    self.env._("Ask the person who manages the server to look at its memory and processor at the busiest hours."),
                ],
            )
        elif config['workers'] and limit and limit < VERY_SLOW_SECONDS:
            self.add(
                'speed', 'warning', self.env._("The time limit is too short for long PDFs"),
                self.env._("Odoo stops anything that takes more than %s seconds, and a long document can need more.", limit),
                [self.env._("In the configuration file of Odoo, set limit_time_real to 120 or more, and restart Odoo.")],
            )
        else:
            self.add('speed', 'ok', self.env._("Printing is fast"), self.env._("The test PDF took %s seconds.", f'{seconds:.1f}'))

    def describe_printed(self, printed):
        if printed.error:
            return f"error, {printed.engine_error or printed.error_type}"
        pdf = printed.pdf
        return ', '.join(filter(None, [
            f"{pdf.pages} page(s)",
            f"{round(pdf.size / 1024)} KB",
            f"{printed.seconds:.1f} s",
            f"{pdf.width}x{pdf.height} mm",
            "blank" if pdf.is_blank else '',
            f"styles {'no' if pdf.without_styles else 'yes' if self.styles_tested else 'not tested'}",
            f"images {len(pdf.images)}",
            f"fonts {' '.join(sorted(pdf.fonts)) or 'none'}",
            printed.engine_error,
        ]))

    # ------------------------------------------------------------------
    # A document of the user
    # ------------------------------------------------------------------

    def check_document(self):
        report = self.checkup.report_id
        server_prints = self.fixed_sample or (self.sample and self.sample.is_right)
        if not report or not server_prints:
            return
        record = self.checkup._get_last_document(report)
        if not record and report.model in self.env and not self.env[report.model].has_access('read'):
            self.explain_no_permission(report)
            return
        if not record:
            self.add(
                'document', 'info', self.env._("There is no \"%s\" to test yet", report.name),
                self.env._("When there is one, check again: the last one will be printed as a test."),
            )
            return
        printed = self.print_pdf(report.report_name, record, address=self.good_address)
        self.facts['Own document'] = f"{report.report_name}: {self.describe_printed(printed)}"
        name = record.display_name
        steps = [
            self.env._("If the design of this document was changed (by an app, by a developer or by hand), start there."),
            self.env._("Send this detail and the technical summary to the person who changed it."),
        ]
        if printed.error_type == 'AccessError':
            self.explain_no_permission(report)
        elif printed.error:
            self.add('document', 'error', self.env._("\"%s\" cannot be printed", report.name), self.env._(
                "The test PDF works, but %s gives an error: the problem is in this document, not in the server.", name,
            ), steps, detail=printed.error[-600:])
        elif not printed.is_right:
            self.add('document', 'error', self.env._("\"%s\" comes out blank or without design", report.name), self.env._(
                "The test PDF comes out right, but %s does not: the problem is in this document, not in the server.", name,
            ), steps, detail=printed.engine_error)
        elif printed.seconds >= VERY_SLOW_SECONDS:
            self.add('document', 'warning', self.env._("\"%s\" takes long to print", report.name), self.env._(
                "%(name)s took %(seconds)s seconds.", name=name, seconds=round(printed.seconds),
            ), [self.env._("Look for big photos in the products, the logo or the signature: they are the usual cause.")])
        elif self.good_address:
            self.add('document', 'ok', self.env._("\"%s\" comes out right with the solution", report.name), self.env._(
                "%(name)s was printed as a test through the address that works. Until you apply the solution, "
                "your customers do not receive it like this.", name=name,
            ))
        else:
            title = self.env._("\"%s\" comes out right", report.name) if self.styles_tested else self.env._("\"%s\" can be printed", report.name)
            self.add('document', 'ok', title, self.env._(
                "%(name)s was printed as a test in %(seconds)s seconds. Nothing was saved or sent.",
                name=name, seconds=f'{printed.seconds:.1f}',
            ))

    def explain_no_permission(self, report):
        self.add(
            'document', 'info', self.env._("You do not have permission to test \"%s\"", report.name),
            self.env._("Your user cannot see everything that this document contains, so it was not tested. The other results are still valid."),
            [self.env._("Ask for permission, or choose another document, and check again.")],
        )

    # ------------------------------------------------------------------
    # Document layout, paper and languages
    # ------------------------------------------------------------------

    def check_layout(self):
        company = self.company
        logo = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'res.partner'), ('res_id', '=', company.partner_id.id), ('res_field', '=', 'image_1920'),
        ], limit=1).file_size
        layout = company.external_report_layout_id.sudo().key
        self.facts['Document layout'] = f"{layout or 'not chosen'}, font {company.font}, logo {round(logo / 1024)} KB"
        if not layout:
            self.add(
                'layout', 'warning', self.env._("The design of your documents is not chosen"),
                self.env._("Odoo uses a very simple one until you choose the layout, the colors and the font of your company."),
                [self.env._("Open the document layout, choose the one you like and save it.")],
                fix='layout',
            )
        if not logo:
            self.add(
                'logo', 'info', self.env._("Your documents have no logo"),
                self.env._("Invoices and quotations look more professional with it."),
                [self.env._("Open the document layout and upload the logo of your company.")],
                fix='layout',
            )
        elif logo > HEAVY_LOGO:
            self.add(
                'logo', 'warning', self.env._("The logo is too heavy"),
                self.env._("It takes %s MB and goes in every PDF: printing is slower and the emails are bigger.", f'{logo / 1024 ** 2:.1f}'),
                [self.env._("Save it with a width of 1000 pixels or less, as PNG or JPG, and upload it again in the document layout.")],
                fix='layout',
            )
        elif layout:
            self.add(
                'layout', 'ok', self.env._("The document layout is chosen"),
                self.env._("With the logo of your company (%s KB).", max(1, round(logo / 1024))),
            )

    def check_paper(self):
        paper = self.company.paperformat_id
        country = self.company.country_id
        usual = self.env.ref(
            'base.paperformat_us' if country.code in LETTER_COUNTRIES else 'base.paperformat_euro', raise_if_not_found=False)
        fix = {'fix': 'paper', 'value': str(usual.id)} if usual else {}
        if not paper:
            self.facts['Paper'] = "not chosen"
            self.add(
                'paper', 'error', self.env._("Your company has no paper format"),
                self.env._("Without it the margins are wrong, and the header is printed over the text."),
                [self.env._("Choose the usual one in your country with the button.")],
                **fix,
            )
            return
        self.facts['Paper'] = (
            f"{paper.format} {paper.orientation}, margins {paper.margin_top:g} {paper.margin_right:g} {paper.margin_bottom:g} "
            f"{paper.margin_left:g}, header {paper.header_spacing}, dpi {paper.dpi}"
        )
        if paper.format == 'custom' and not (paper.page_height and paper.page_width):
            self.add(
                'paper', 'error', self.env._("The paper format has no size"),
                self.env._("\"%s\" is a custom format, but its height or its width is empty.", paper.name),
                [self.env._("Write them in Settings > Technical > Paper Format, or choose a standard format with the button.")],
                **fix,
            )
        elif paper.header_spacing > paper.margin_top:
            self.add(
                'paper', 'warning', self.env._("The header can come out cut"),
                self.env._(
                    "In \"%(paper)s\" the header needs %(spacing)s mm and the top margin only leaves %(margin)s mm.",
                    paper=paper.name, spacing=paper.header_spacing, margin=f'{paper.margin_top:g}',
                ),
                [self.env._("Correct it in Settings > Technical > Paper Format, or choose a standard format with the button.")],
                **fix,
            )
        elif country and usual and paper.format in ('A4', 'Letter') and paper.format != usual.format:
            self.add(
                'paper', 'info', self.env._("Your paper is not the usual one in your country"),
                self.env._(
                    "Your documents are printed in %(paper)s, and in %(country)s the usual one is %(usual)s.",
                    paper=paper.name, country=country.name, usual=usual.name,
                ),
                [self.env._("If it is not on purpose, change it with the button.")],
                **fix,
            )
        else:
            self.add('paper', 'ok', self.env._("The paper format is right"), paper.name)

    def check_languages(self):
        """Without the right fonts, the text of some languages comes out as empty boxes."""
        for lang in self.env['res.lang'].search([]):
            prefix = lang.code[:2]
            if prefix not in LANGUAGE_FONTS:
                continue
            code = lang.code.replace('_', '-').lower() if prefix == 'zh' else prefix
            try:
                process = subprocess.run(['fc-list', f':lang={code}', 'family'], capture_output=True, timeout=20, check=False)
            except (OSError, subprocess.SubprocessError):
                return  # the server does not have the program that lists the fonts
            if process.returncode or process.stdout.strip():
                continue
            self.facts[f'Fonts for {code}'] = "missing"
            self.add(
                'languages', 'warning', self.env._("There are no fonts for %s", lang.name),
                self.env._("The texts in this language come out as empty boxes, because the server has no font with its characters."),
                [self.env._(
                    "Ask the person who manages the server to install the package %s (or another font for that language) and to restart Odoo.",
                    LANGUAGE_FONTS[prefix],
                )],
            )

    # ------------------------------------------------------------------
    # Server
    # ------------------------------------------------------------------

    def check_server(self):
        results = len(self.results)
        workers, memory = config['workers'], config['limit_memory_hard'] or 0
        delay = get_parameter(self.env, 'report.print_delay')
        self.facts['Server'] = (
            f"workers {workers}, time limits {config['limit_time_cpu']}/{config['limit_time_real']} s, "
            f"memory limit {round(memory / 1024 ** 2)} MB, proxy mode {'yes' if config['proxy_mode'] else 'no'}, "
            f"print delay {delay or DEFAULT_PRINT_DELAY} ms"
        )
        if workers and 0 < memory < MIN_MEMORY:
            self.add(
                'memory', 'warning', self.env._("The memory limit is too low for PDFs"),
                self.env._(
                    "The PDF engine shares the limit of the worker that starts it (%s MB). With long documents it stops halfway.",
                    round(memory / 1024 ** 2),
                ),
                [self.env._("In the configuration file of Odoo, set limit_memory_hard to 2684354560 (2.5 GB) and restart Odoo.")],
            )
        if delay.isdigit() and int(delay) > 3 * DEFAULT_PRINT_DELAY:
            self.add(
                'delay', 'warning', self.env._("Odoo waits too long in each PDF"),
                self.env._(
                    "Somebody told Odoo to wait %s seconds before it creates the pages (report.print_delay). It usually waits one.",
                    f'{int(delay) / 1000:g}',
                ),
                [self.env._("Go back to the usual wait with the button.")],
                fix='print_delay',
            )
        free = shutil.disk_usage(tempfile.gettempdir()).free
        if free < MIN_FREE_DISK:
            self.add(
                'disk', 'error', self.env._("The disk of the server is almost full"),
                self.env._("Only %s MB are left in the temporary folder, where the PDF files are prepared.", round(free / 1024 ** 2)),
                [self.env._("Ask the person who manages the server to make room.")],
            )
        if len(self.results) == results:
            self.add(
                'server', 'ok', self.env._("The server has enough room to print"),
                self.env._("The limits of memory, time and disk are fine."),
            )

    def get_summary(self):
        """Text to send to the technician or to copy in a forum: without names, addresses, documents or folders."""
        module = self.env['ir.module.module'].sudo().search([('name', '=', 'myndaris_pdf_checkup')], limit=1)
        facts = {
            'PDF Print Checkup': module.latest_version,
            'Odoo': f"{release.version}, Python {platform.python_version()}, {platform.system()}",
            **self.facts,
            'Results': ', '.join(f"{result['code']} {result['state']}" for result in self.results),
        }
        return '\n'.join(f"{name}: {value}" for name, value in facts.items())
