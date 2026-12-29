""" Logic without Odoo dependencies: address rules, filter of custom code, consent cookie and limits. """
import hashlib
import re
import secrets
import threading
import time
from html import escape
from html.parser import HTMLParser
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

NECESSARY = 'necessary'
# In the order of the flags of the consent cookie, from the least to the most intrusive.
OPTIONAL_CATEGORIES = ('preferences', 'statistics', 'marketing')

RULE_RE = re.compile(r'(?P<host>[a-z0-9-]+(?:\.[a-z0-9-]+)*(?:\.\*)?)(?P<path>/\S*)?')
CHOICE_RE = re.compile(r'(\d{1,9})\.([01]{3})\.(\d{10})\.([0-9a-f]{32})')
# "google.*" stands for google.com, google.es, google.co.uk...
WILDCARD_SUFFIX_RE = re.compile(r'[a-z]{2,3}(?:\.[a-z]{2})?')
CODE_URL_RE = re.compile(r'(?:https?:)?//[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d+)?(?:/[^\s"\'<>`\\]*)?', re.I)
SCRIPT_TYPES = {
    '', 'module', 'text/javascript', 'application/javascript', 'text/ecmascript',
    'application/ecmascript', 'application/x-javascript', 'text/jscript',
}


def parse_rule(text):
    """ Split "www.example.com/path" into ('example.com', '/path'), or return None if it is not valid.

    The path can end with the beginning of some values of the address: "/tag.js?id=AW-".
    """
    text = re.sub(r'^(?:[a-z]+:)?//', '', (text or '').strip().lower()).removeprefix('www.')
    match = RULE_RE.fullmatch(text)
    if not match or '.' not in match['host']:
        return None
    path, _separator, query = (match['path'] or '').partition('?')
    return match['host'], path.rstrip('/') + ('?' + query if query else '')


def split_lines(text):
    """ Return the values of a list written with line breaks, commas or spaces. """
    return [value for value in re.split(r'[\s,;]+', text or '') if value]


def host_matches(host, rule_host):
    if rule_host.endswith('.*'):
        name = rule_host[:-1]
        position = 0 if host.startswith(name) else host.find('.' + name) + 1
        if not position and not host.startswith(name):
            return False
        return bool(WILDCARD_SUFFIX_RE.fullmatch(host[position + len(name):]))
    return host == rule_host or host.endswith('.' + rule_host)


def path_matches(path, query, rule_path):
    rule_path, _separator, rule_query = rule_path.partition('?')
    if rule_path and path != rule_path and not path.startswith(rule_path + '/'):
        return False
    values = query.split('&')
    return all(any(value.startswith(start) for value in values) for start in rule_query.split('&'))


def split_url(url):
    """ Return (host, path, query) in lower case, or three None for local or invalid addresses. """
    try:
        parts = urlsplit(str(url or '').strip().lower())
        if parts.scheme not in ('', 'http', 'https') or not parts.hostname:
            return None, None, None
        return parts.hostname, parts.path, parts.query
    except ValueError:
        return None, None, None


def sort_rules(rules):
    """ Most specific rules first: the first match wins. The order of equal rules is kept. """
    return tuple(sorted(rules, key=lambda rule: (-len(rule[1]), -len(rule[0]))))


def find_rule(url, rules):
    """ Return the first (host, path, category, service_id) rule that matches the address, or None. """
    host, path, query = split_url(url)
    if not host:
        return None
    for rule in rules:
        if host_matches(host, rule[0]) and path_matches(path, query, rule[1]):
            return rule
    return None


def is_external(url, own_hosts):
    host, _path, _query = split_url(url)
    return bool(host) and not any(
        host == own or host.endswith('.' + own) for own in own_hosts if own)


def find_code_rules(content, rules, keywords):
    """ Return the rules and the unknown addresses found in the text of an inline script. """
    content = (content or '').replace('\\/', '/')
    found, unknown = [], []
    for url in CODE_URL_RE.findall(content):
        rule = find_rule(url, rules)
        if rule:
            found.append(rule)
        else:
            unknown.append(url)
    for keyword, category, service_id in keywords:
        if re.search(r'(?<![\w$])' + re.escape(keyword), content):
            found.append((keyword, '', category, service_id))
    return found, unknown


def classify(tag, attrs, rules, keywords=(), content='', own_hosts=(), unknown_category=None):
    """ Return the category that an element needs before it can load, or None if it can load.

    :param unknown_category: category for other websites without a rule, or None to let them load
    """
    explicit = str(attrs.get('data-cookie-category') or '').strip().lower()
    if tag == 'script':
        script_type = str(attrs.get('type') or '').strip().lower()
        if script_type not in SCRIPT_TYPES and not (script_type == 'text/plain' and explicit):
            return None  # data, templates or scripts that something else has already blocked
    if explicit == NECESSARY:
        return None
    if explicit in OPTIONAL_CATEGORIES:
        return explicit
    src = attrs.get('src')
    if src:
        rule = find_rule(src, rules)
        if rule:
            return None if rule[2] == NECESSARY else rule[2]
        # Unknown images are common and harmless, for example those of a CDN.
        if tag != 'img' and unknown_category and is_external(src, own_hosts):
            return unknown_category
        return None
    if tag != 'script' or not content:
        return None
    found, unknown = find_code_rules(content, rules, keywords)
    categories = {rule[2] for rule in found}
    if unknown_category and 'createElement' in content and any(is_external(url, own_hosts) for url in unknown):
        categories.add(unknown_category)
    return next((category for category in reversed(OPTIONAL_CATEGORIES) if category in categories), None)


def hold_attributes(tag, attrs, category):
    """ Return the attributes of an element that the browser must not load until there is consent. """
    attrs = dict(attrs)
    src = attrs.pop('src', None)
    if tag == 'script':
        if attrs.get('type') not in (None, '', 'text/plain'):
            attrs['data-mcc-type'] = attrs['type']
        attrs['type'] = 'text/plain'
    elif tag == 'iframe':
        attrs['src'] = 'about:blank'
    if src:
        attrs['data-mcc-src'] = src
    attrs['data-mcc-category'] = category
    return attrs


class _ElementFinder(HTMLParser):
    """ Find the start tags to check, with their position and the text of the scripts. """

    def __init__(self, code):
        super().__init__(convert_charrefs=False)
        self.elements = []
        self._script = None
        self._line_starts = [0] + [match.end() for match in re.finditer('\n', code)]
        self.feed(code)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag not in ('script', 'iframe', 'img'):
            return
        line, column = self.getpos()
        element = {
            'tag': tag,
            'attrs': dict(reversed(attrs)),  # browsers keep the first of the repeated attributes
            'start': self._line_starts[line - 1] + column,
            'length': len(self.get_starttag_text()),
            'content': '',
        }
        self.elements.append(element)
        self._script = element if tag == 'script' else self._script

    def handle_endtag(self, tag):
        if tag == 'script':
            self._script = None

    def handle_data(self, data):
        if self._script:
            self._script['content'] += data


def find_elements(code):
    return _ElementFinder(code or '').elements


def filter_code(code, get_category):
    """ Block the elements of a piece of HTML that need consent. The rest is kept character by character.

    :param get_category: function that receives an element of `find_elements` and returns its category or None
    """
    code = code or ''
    result, position = [], 0
    for element in find_elements(code):
        category = get_category(element)
        if not category:
            continue
        attrs = hold_attributes(element['tag'], element['attrs'], category)
        result += [
            code[position:element['start']],
            '<%s%s>' % (element['tag'], ''.join(
                ' %s' % name if value is None else ' %s="%s"' % (name, escape(str(value)))
                for name, value in attrs.items())),
        ]
        position = element['start'] + element['length']
    return ''.join(result) + code[position:]


def parse_choice(value, version, days, now):
    """ Return the categories accepted in a consent cookie, or None if it is missing, old or not valid. """
    match = CHOICE_RE.fullmatch(value or '')
    if not match or int(match[1]) != version or not -86400 <= now - int(match[3]) < days * 86400:
        return None
    return {category for category, flag in zip(OPTIONAL_CATEGORIES, match[2]) if flag == '1'}


def get_client_key(address):
    """ Return the network of a visitor, or None if it is not known.

    The addresses that are not public belong to a local network or to a proxy that does not say who the visitor
    is: many different people can be behind them.
    """
    try:
        ip = ip_address(address or '')
    except ValueError:
        return None
    ip = getattr(ip, 'ipv4_mapped', None) or ip
    if not ip.is_global:
        return None
    # A single IPv6 connection usually has a whole /64 network.
    return str(ip_network((ip, 64 if ip.version == 6 else 32), strict=False))


class RateLimiter:
    """ Count what each client does in a minute.

    The counts are only in the memory of the process, with a hash of the client whose key changes every minute.
    """

    def __init__(self, limit, period=60):
        self.limit = limit
        self.period = period
        self._lock = threading.Lock()
        self._current = None
        self._salt = b''
        self._counts = {}

    def allow(self, client):
        """ Count one more action, and return whether the client is still within the limit. """
        current = int(time.monotonic() // self.period)
        with self._lock:
            if current != self._current:
                self._current, self._salt, self._counts = current, secrets.token_bytes(16), {}
            key = hashlib.blake2b(client.encode(), key=self._salt, digest_size=16).digest()
            self._counts[key] = self._counts.get(key, 0) + 1
            return self._counts[key] <= self.limit


def readable_color(background):
    """ Return the text color, white or almost black, with more contrast on a #RRGGBB background. """
    channels = [int(background[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    return '#FFFFFF' if 1.05 / (luminance + 0.05) >= (luminance + 0.05) / 0.05 else '#000000'
