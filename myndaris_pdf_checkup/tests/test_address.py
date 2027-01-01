import socket
from unittest.mock import patch

import requests

from odoo.tests import TransactionCase, tagged

from odoo.addons.myndaris_pdf_checkup.tools.address import TestedAddress, ask, describe_address
from odoo.addons.myndaris_pdf_checkup.tools.engine import get_engine_error


class FakeResponse:
    def __init__(self, status=200, location=None, content=b'file'):
        self.status_code = status
        self.is_redirect = bool(location)
        self.headers = {'Location': location}
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, size):
        yield self.content


@tagged('post_install', '-at_install')
class TestAddress(TransactionCase):

    def ask(self, *replies, address='https://erp.example.com'):
        self.asked = []
        replies = list(replies)

        def get(session, url, **kwargs):
            self.asked.append(url)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        with patch.object(socket, 'getaddrinfo', lambda host, port: []), patch.object(requests.Session, 'get', get):
            return ask(address, '/file.png')

    def test_right_address(self):
        answer = self.ask(FakeResponse())
        self.assertEqual((answer.code, answer.content), ('ok', b'file'))
        self.assertEqual(self.asked, ['https://erp.example.com/file.png'])

    def test_incomplete_address(self):
        for address in ('erp.example.com', '', 'file:///etc/passwd', 'http://', 'http://[bad'):
            self.assertEqual(self.ask(address=address).code, 'incomplete', address)
            self.assertFalse(self.asked)

    def test_unknown_name(self):
        def fail(host, port):
            raise socket.gaierror
        with patch.object(socket, 'getaddrinfo', fail):
            self.assertEqual(ask('https://erp.example.com', '/').code, 'unknown')

    def test_connection_problems(self):
        problems = {
            'timeout': requests.exceptions.ConnectTimeout(),
            'refused': requests.exceptions.ConnectionError(),
            'certificate': requests.exceptions.SSLError(),
            'failed': requests.exceptions.ChunkedEncodingError(),
        }
        for code, problem in problems.items():
            self.assertEqual(self.ask(problem).code, code)
        answer = self.ask(FakeResponse(502))
        self.assertEqual((answer.code, answer.detail), ('status', '502'))

    def test_redirections_stay_in_the_same_host(self):
        answer = self.ask(FakeResponse(301, 'https://erp.example.com/file.png'), FakeResponse(), address='http://erp.example.com')
        self.assertEqual(answer.code, 'ok')
        answer = self.ask(FakeResponse(302, 'https://other.example.org/login'))
        self.assertEqual(answer.code, 'elsewhere')
        self.assertEqual(self.asked, ['https://erp.example.com/file.png'], "The other host must not receive any request")
        self.assertEqual(self.ask(*[FakeResponse(302, '/again')] * 9).code, 'elsewhere')

    def test_only_the_checkup_changes_the_address(self):
        Report = self.env['ir.actions.report']
        usual = Report._get_report_url()
        sent_by_a_user = Report.with_context(myndaris_pdf_address='http://bad.example.org')
        self.assertEqual(sent_by_a_user._get_report_url(), usual)
        tested = Report.with_context(myndaris_pdf_address=TestedAddress('http://127.0.0.1:8069'))
        self.assertEqual(tested._get_report_url(), 'http://127.0.0.1:8069')

    def test_summary_does_not_say_names(self):
        self.assertEqual(describe_address('https://erp.example.com'), "https, name with domain")
        self.assertEqual(describe_address('http://127.0.0.1:8069'), "http, this same server")
        self.assertEqual(describe_address('http://192.168.1.10'), "http, IP address")
        self.assertEqual(describe_address('erp.example.com'), "incomplete")
        self.assertEqual(
            get_engine_error(["wkhtmltopdf: Error: https://erp.example.com/x\nExit with code 1 due to network error: HostNotFoundError\n"]),
            "Exit with code 1 due to network error: HostNotFoundError",
        )
