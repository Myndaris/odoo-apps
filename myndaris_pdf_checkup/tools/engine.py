"""The program that turns the documents into PDF."""
import logging
import re
import subprocess
import threading
from contextlib import contextmanager
from typing import NamedTuple

from odoo.tools.misc import find_in_path

LOGGERS = (
    'odoo.addons.base_report_wkhtmltox.models.ir_actions_report',
    'odoo.addons.base_report_paper_muncher.models.ir_actions_report',
)
OTHER_FOLDERS = {'paper-muncher': '/opt/paper-muncher/bin/paper-muncher'}


class Engine(NamedTuple):
    name: str
    version: str = ''
    is_complete: bool = True  # False: without the patched Qt that prints headers and footers


def find_engine(name):
    """Return the program installed right now, or None. Odoo only looks for it when it starts."""
    try:
        program = find_in_path(name)
    except OSError:
        program = OTHER_FOLDERS.get(name)
    if not program:
        return None
    try:
        process = subprocess.run(
            [program, '--version'], capture_output=True, encoding='utf-8', errors='replace', timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    version = re.search(r'\d+(\.\d+)+', process.stdout)
    if not version:
        return None
    return Engine(name, version[0], name != 'wkhtmltopdf' or '(with patched qt)' in process.stdout)


class _Listener(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.thread = threading.get_ident()
        self.messages = []

    def emit(self, record):
        if record.thread == self.thread:
            self.messages.append(record.getMessage())


@contextmanager
def listen_to_engine():
    """Collect what the PDF engine complains about: Odoo only writes it in the log of the server."""
    listener = _Listener()
    loggers = [logging.getLogger(name) for name in LOGGERS]
    for logger in loggers:
        logger.addHandler(listener)
    try:
        yield listener.messages
    finally:
        for logger in loggers:
            logger.removeHandler(listener)


def get_engine_error(messages):
    """The part of the messages without paths or addresses: Exit with code 1 due to network error: HostNotFoundError"""
    for message in messages:
        if match := re.search(r'Exit with code \d+[\w :]*', message):
            return match[0].strip()
        # Odoo translates this one: Wkhtmltopdf failed (error code: -11), Errore wkhtmltopdf (codice: -11)
        if match := re.search(r'wkhtml\w*pdf(?!:)[^\n(（]*[(（][^\n)）]*?(-?\d+)[)）]', message, re.IGNORECASE):
            return f'error code: {match[1]}'
    return ''
