import ipaddress
from urllib.parse import urlsplit

# Names that only work inside a network or a computer.
PRIVATE_ENDINGS = ('.home', '.internal', '.lan', '.local', '.localhost', '.test')


def is_public_url(url):
    """ Return whether anybody could open this address, as far as it can be known without trying. """
    parts = urlsplit(url)
    host = parts.hostname or ''
    if parts.scheme != 'https':
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return '.' in host and not host.endswith(PRIVATE_ENDINGS)
