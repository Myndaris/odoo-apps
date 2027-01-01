"""Ask an address of this server for a file, as the PDF engine does when it prints."""
import socket
import time
from typing import NamedTuple
from urllib.parse import urljoin, urlsplit

import requests

CONNECT_TIMEOUT = 4  # seconds
READ_TIMEOUT = 10
MAX_BYTES = 8 * 1024 * 1024
MAX_REDIRECTS = 3


class TestedAddress(str):
    """Address that the checkup tries. With its own type, nobody can send one in the context of a request."""


class Answer(NamedTuple):
    code: str  # ok, incomplete, unknown, refused, timeout, certificate, elsewhere, status or failed
    detail: str = ''
    content: bytes = b''
    seconds: float = 0.0


def ask(base_url, path):
    """Never goes to another host: a redirection to a different one is reported, not followed."""
    start = time.monotonic()
    host = _get_host(base_url)
    if not host:
        return Answer('incomplete')
    try:
        socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return Answer('unknown', seconds=time.monotonic() - start)
    with requests.Session() as session:
        session.trust_env = False  # the PDF engine does not use the proxy of the system either
        try:
            answer = _follow(session, urljoin(base_url, path), host)
        except requests.exceptions.SSLError:
            answer = Answer('certificate')
        except requests.exceptions.Timeout:
            answer = Answer('timeout')
        except requests.exceptions.ConnectionError:
            answer = Answer('refused')
        except (requests.exceptions.RequestException, ValueError, OSError) as error:
            answer = Answer('failed', detail=type(error).__name__)
    return answer._replace(seconds=time.monotonic() - start)


def _get_host(url):
    try:
        parts = urlsplit(url or '')
        return parts.hostname if parts.scheme in ('http', 'https') else None
    except ValueError:
        return None


def _follow(session, url, host):
    for _attempt in range(MAX_REDIRECTS + 1):
        with session.get(
            url, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), allow_redirects=False, stream=True,
        ) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers['Location'])
                if _get_host(url) != host:
                    return Answer('elsewhere')
                continue
            if response.status_code != 200:
                return Answer('status', detail=str(response.status_code))
            content = b''
            for chunk in response.iter_content(64 * 1024):
                content += chunk
                if len(content) > MAX_BYTES:
                    break
            return Answer('ok', content=content)
    return Answer('elsewhere')


def describe_address(url):
    """Kind of address, for the technical summary: it does not say the name of the server."""
    host = _get_host(url)
    if not host:
        return "incomplete"
    scheme = urlsplit(url).scheme
    if host in ('localhost', '127.0.0.1', '::1'):
        return f"{scheme}, this same server"
    if host.replace('.', '').isdigit() or ':' in host:
        return f"{scheme}, IP address"
    return f"{scheme}, name with domain" if '.' in host else f"{scheme}, name without domain"
