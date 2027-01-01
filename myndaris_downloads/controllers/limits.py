import ipaddress
import threading
import time

from odoo.http import request

# Forms that can be sent per hour from the same internet address.
MAX_PER_VISITOR_HOUR = 20

# Times of the last ones by database and internet address. They are only in the memory of the server process, during one
# hour: the addresses are never saved.
_recent_visitors = {}
_lock = threading.Lock()


def _get_visitor_address():
    """ Return the internet address of the visitor.

    If Odoo is behind a web server without the option `proxy_mode`, all the visitors seem to come from the address of
    that server: there is no limit then, because a few visitors would use it up for everybody.
    """
    address = request.httprequest.remote_addr
    client = request.httprequest.headers.get('X-Forwarded-For', '').rpartition(',')[2].strip()
    try:
        if client and client != address and ipaddress.ip_address(address).is_private:
            return None
    except ValueError:
        return None
    return address


def is_visitor_limit_reached():
    """ Count what the visitor sends, unless they have already sent too much in the last hour. """
    address = _get_visitor_address()
    if not address:
        return False
    key = (request.env.cr.dbname, address)
    now = time.monotonic()
    with _lock:
        for other_key, times in list(_recent_visitors.items()):
            if times[-1] <= now - 3600:
                del _recent_visitors[other_key]
        times = [moment for moment in _recent_visitors.get(key, ()) if moment > now - 3600]
        if len(times) >= MAX_PER_VISITOR_HOUR:
            return True
        _recent_visitors[key] = [*times, now]
    return False
