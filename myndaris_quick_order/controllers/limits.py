import ipaddress
import threading
import time

from odoo.http import request

# Requests per minute of the same customer, or of the same internet address if they have not signed in. What takes the
# time of the server are the lines, so the sum of those of all the requests also has a limit: ten orders of 300 lines.
LIMITS_PER_MINUTE = {'search': 240, 'check': 180, 'import': 20, 'cart': 20, 'list': 40, 'lines': 3000}

# Times and sizes of the last requests. They are only in the memory of the server process, during one minute: the
# addresses are never saved.
_recent_requests = {}
_lock = threading.Lock()


def _get_visitor_key():
    """ Return who sends the request.

    If Odoo is behind a web server without the option `proxy_mode`, all the visitors seem to come from the address of
    that server: they have no limit then, because a few of them would use it up for everybody.
    """
    if not request.env.user._is_public():
        return request.env.uid
    address = request.httprequest.remote_addr
    client = request.httprequest.headers.get('X-Forwarded-For', '').rpartition(',')[2].strip()
    try:
        if client and client != address and ipaddress.ip_address(address).is_private:
            return None
    except ValueError:
        return None
    return address


def is_limit_reached(kind, size=1):
    """ Count the request, or its lines, unless there have already been too many in the last minute. """
    visitor = _get_visitor_key()
    if not visitor:
        return False
    key = (request.env.cr.dbname, kind, visitor)
    now = time.monotonic()
    with _lock:
        for other_key, requests in list(_recent_requests.items()):
            if requests[-1][0] <= now - 60:
                del _recent_requests[other_key]
        requests = [(moment, other) for moment, other in _recent_requests.get(key, ()) if moment > now - 60]
        if sum(other for _moment, other in requests) + size > LIMITS_PER_MINUTE[kind]:
            return True
        _recent_requests[key] = [*requests, (now, size)]
    return False
