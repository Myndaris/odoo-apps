from odoo.tests import BaseCase, tagged

from ..tools import (
    RateLimiter, classify, filter_code, find_elements, find_rule, get_client_key, parse_choice, parse_rule,
    readable_color, sort_rules,
)

RULES = sort_rules([
    ('google.*', '/maps', 'marketing', 1),
    ('google.com', '/recaptcha', 'necessary', 2),
    ('googletagmanager.com', '', 'statistics', 3),
    ('googletagmanager.com', '/gtag/js?id=aw-', 'marketing', 6),
    ('x.com', '', 'marketing', 4),
])
CONSENT_ID = 'ab' * 16


@tagged('-at_install', 'post_install')
class TestTools(BaseCase):

    def _filter(self, code, unknown_category='marketing'):
        return filter_code(code, lambda element: classify(
            element['tag'], element['attrs'], RULES, keywords=[('fbq(', 'marketing', 5)],
            content=element['content'], own_hosts={'example.com'}, unknown_category=unknown_category))

    def test_parse_rule(self):
        self.assertEqual(parse_rule('https://www.Example.com/Maps/'), ('example.com', '/maps'))
        self.assertEqual(parse_rule('google.*'), ('google.*', ''))
        self.assertEqual(parse_rule('example.com/tag.js?id=AW-'), ('example.com', '/tag.js?id=aw-'))
        for text in ('', 'localhost', '*.example.com', 'two words.com', 'https://'):
            self.assertIsNone(parse_rule(text), text)

    def test_find_rule(self):
        for url, category in [
            ('https://www.google.es/maps/embed?pb=1', 'marketing'),
            ('//maps.google.co.uk/maps', 'marketing'),
            ('https://www.google.com/recaptcha/api.js', 'necessary'),
            ('https://platform.x.com/widgets.js', 'marketing'),
            ('https://fedex.com/', None),
            ('https://google.example.com/maps', None),
            ('https://www.google.com/mapsearch', None),
            ('https://www.googletagmanager.com/gtag/js?id=G-1', 'statistics'),
            ('https://www.googletagmanager.com/gtag/js?id=AW-1', 'marketing'),
            ('https://www.googletagmanager.com/gtag/js?l=layer&id=AW-1', 'marketing'),
            ('https://www.googletagmanager.com/gtag/js?other=id=AW-1', 'statistics'),
            ('https://www.googletagmanager.com/gtm.js?id=GTM-1', 'statistics'),
            ('https://www.googletagmanager.com/gtag/js', 'statistics'),
            ('/web/static/x.js', None),
            ('about:blank', None),
            ('http://[broken', None),
        ]:
            rule = find_rule(url, RULES)
            self.assertEqual(rule and rule[2], category, url)

    def test_filter_known_script(self):
        code = '<p>A &nbsp;</p>\n<script async src="https://www.googletagmanager.com/gtag/js?id=G-1&amp;x=2"></script><b>'
        script, = find_elements(self._filter(code))
        self.assertEqual(script['attrs'], {
            'async': None,
            'type': 'text/plain',
            'data-mcc-src': 'https://www.googletagmanager.com/gtag/js?id=G-1&x=2',
            'data-mcc-category': 'statistics',
        })
        self.assertTrue(self._filter(code).startswith('<p>A &nbsp;</p>\n<script '))
        self.assertTrue(self._filter(code).endswith('></script><b>'))

    def test_filter_inline_script(self):
        blocked = [
            '<script>window.fbq("track", "Lead")</script>',
            '<script>j.src="https://www.googletagmanager.com/gtm.js?id="+i</script>',
            '<script>s = document.createElement("script"); s.src = "//chat.example.net/a.js"</script>',
            '<script data-cookie-category="preferences">chat()</script>',
            '<script type="text/plain" data-cookie-category="preferences">chat()</script>',
        ]
        for code in blocked:
            self.assertIn('data-mcc-category', self._filter(code), code)

    def test_filter_keeps_the_rest(self):
        code = '\r\n'.join([
            '<!-- <script src="https://x.com/a.js"></script> -->',
            '<meta name="a" content="<script>">',
            '<script>if (a < b && c > d) { menu("x.com") }</script>',
            '<script type="application/ld+json">{"sameAs": "https://x.com/shop"}</script>',
            '<script src="https://www.google.com/recaptcha/api.js"></script>',
            '<script src="https://static.example.com/a.js"></script>',
            '<script src="https://other.example.net/a.js" data-cookie-category="necessary"></script>',
            '<img src="https://images.example.net/a.png"/>',
        ])
        self.assertEqual(self._filter(code), code)

    def test_filter_explicit_category(self):
        """ The category written in the element goes before the one of its address. """
        code = '<iframe src="https://x.com/a" data-cookie-category="%s"></iframe>'
        self.assertEqual(self._filter(code % 'necessary'), code % 'necessary')
        self.assertIn('data-mcc-category="marketing"', self._filter(code % 'other'))
        frame, = find_elements(self._filter(code % 'statistics'))
        self.assertEqual(frame['attrs'], {
            'src': 'about:blank',
            'data-cookie-category': 'statistics',
            'data-mcc-src': 'https://x.com/a',
            'data-mcc-category': 'statistics',
        })

    def test_filter_unknown(self):
        code = '<iframe src="https://other.example.net/"></iframe>'
        self.assertIn('data-mcc-category="marketing"', self._filter(code))
        self.assertEqual(self._filter(code, unknown_category=None), code)

    def test_parse_choice(self):
        now = 1_800_000_000
        cookie = '2.011.%s.%s' % (now - 100, CONSENT_ID)
        self.assertEqual(parse_choice(cookie, 2, 180, now), {'statistics', 'marketing'})
        self.assertEqual(parse_choice(cookie.replace('.011.', '.000.'), 2, 180, now), set())
        self.assertIsNone(parse_choice(cookie, 3, 180, now), "The banner has changed")
        self.assertIsNone(parse_choice(cookie, 2, 180, now + 181 * 86400), "The answer has expired")
        for value in (None, '', '{}', cookie[:-1], cookie + '0'):
            self.assertIsNone(parse_choice(value, 2, 180, now))

    def test_client_key(self):
        self.assertEqual(get_client_key('8.8.8.8'), get_client_key('::ffff:8.8.8.8'))
        self.assertNotEqual(get_client_key('8.8.8.8'), get_client_key('8.8.8.9'))
        self.assertEqual(get_client_key('2a00:1450::1'), get_client_key('2a00:1450::ffff:2'), "The same connection")
        for address in ('127.0.0.1', '10.0.0.4', '192.168.1.2', '::1', '', None, 'other'):
            self.assertIsNone(get_client_key(address), "It can be a proxy with many visitors behind")

    def test_rate_limiter(self):
        limiter = RateLimiter(2, period=10 ** 9)
        self.assertEqual([limiter.allow('a') for _i in range(4)], [True, True, False, False])
        self.assertTrue(limiter.allow('b'), "Each client has its own limit")
        self.assertNotIn('a', limiter._counts, "The client is not kept")

    def test_readable_color(self):
        self.assertEqual(readable_color('#1F2937'), '#FFFFFF')
        self.assertEqual(readable_color('#FFD400'), '#000000')
