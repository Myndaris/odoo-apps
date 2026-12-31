import json
import time

from lxml import html

from odoo.tests import HttpCase, tagged

from ..controllers import main
from ..models import cookie_consent
from ..tools import RateLimiter

CONSENT_ID = 'ab' * 16
VIDEO_URL = 'https://www.youtube.com/embed/abc'
SCRIPT_URL = 'https://www.youtube.com/iframe_api'
# The address of the video belongs to marketing: the attribute data-cookie-category goes before it.
CATEGORY_ATTRIBUTE_CODE = """
(async () => {
    const api = window.myndarisCookieConsent;
    const VIDEO_URL = "https://www.youtube.com/embed/abc";
    const SCRIPT_URL = "https://www.youtube.com/iframe_api";
    const UNKNOWN_URL = "https://unknown.example.net/x";
    const wrapEl = document.querySelector("#wrap");
    const wait = () => new Promise((resolve) => setTimeout(resolve, 50));
    const check = (el, category, message) => {
        const isHeld = (el.dataset.mccCategory || "") === category;
        const isBlocked = el.tagName === "IFRAME"
            ? el.getAttribute("src") === "about:blank"
            : !el.getAttribute("src");
        if (!isHeld || isBlocked !== !!category) {
            throw new Error(`${message}: ${el.outerHTML}`);
        }
    };
    const add = async (tag, category, url, isCategoryLast) => {
        const el = document.createElement(tag);
        if (isCategoryLast) {
            el.src = url;
        }
        el.dataset.cookieCategory = category;
        if (!isCategoryLast) {
            el.src = url;
        }
        wrapEl.append(el);
        await wait();
        return el;
    };

    const byId = (id) => document.getElementById(id);
    check(byId("necessary_script"), "", "Necessary script of the page");
    check(byId("necessary_frame"), "", "Necessary frame of the page");
    check(byId("statistics_frame"), "statistics", "Statistics frame of the page");
    check(byId("plain_frame"), "marketing", "Frame without the attribute");

    check(await add("iframe", "necessary", VIDEO_URL), "", "Necessary frame added later");
    check(await add("iframe", "necessary", VIDEO_URL, true), "", "Necessary frame, attribute after the address");
    check(await add("script", "necessary", SCRIPT_URL), "", "Necessary script added later");
    check(await add("script", "necessary", SCRIPT_URL, true), "", "Necessary script, attribute after the address");
    check(await add("iframe", "other", VIDEO_URL), "marketing", "Value that does not exist");
    const unknownEl = await add("iframe", " Statistics ", UNKNOWN_URL);
    check(unknownEl, "statistics", "Frame of an unknown website");
    check(await add("script", "statistics", UNKNOWN_URL), "statistics", "Script of an unknown website");
    const popupEl = await add("iframe", "statistics", VIDEO_URL);
    popupEl.src = "";
    if (popupEl.dataset.mccCategory) {
        throw new Error("Odoo empties the frames when it closes a pop-up: there is nothing to block");
    }
    popupEl.src = VIDEO_URL;
    check(popupEl, "statistics", "Frame of a pop-up opened again");

    api.save(["statistics"], "custom");
    await wait();
    const frameEl = byId("statistics_frame");
    for (const el of [frameEl, unknownEl, popupEl]) {
        check(el, "", "Frame released");
    }
    check(byId("plain_frame"), "marketing", "Marketing has not been accepted");
    wrapEl.prepend(frameEl);
    await wait();
    check(frameEl, "", "Frame moved after its release");
    frameEl.src = `${VIDEO_URL}?again`;
    check(frameEl, "", "Frame with another address after its release");
    console.log("test successful");
})().catch((error) => console.error(error.message));
"""


@tagged('-at_install', 'post_install')
class TestCookieConsentRendering(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.websites = cls.env['website'].search([])
        cls.websites.write({
            'cookie_consent_enabled': True,
            'cookie_consent_preferences': True,
            'cookie_consent_statistics': True,
            'cookie_consent_marketing': True,
            'cookie_consent_google_advanced': False,
            'cookie_consent_credit': False,
            'cookie_consent_log': True,
            'cookie_consent_title': "Cookies <b>here</b>",
            'google_analytics_key': 'G-TEST',
            'cookies_bar': True,
            'cdn_activated': False,
            'custom_code_head': '<script id="pixel">fbq("init", "1")</script><meta name="my-check" content="1"/>',
            'custom_code_footer': '<script id="menu">openMenu()</script>',
        })
        cls.env['website.page'].create({
            'name': "Cookie test",
            'type': 'qweb',
            'key': 'myndaris_cookie_consent.page_test',
            'url': '/cookie-consent-test',
            'is_published': True,
            'arch': """<t t-name="myndaris_cookie_consent.page_test">
                <t t-call="website.layout">
                    <div id="wrap">
                        <iframe id="static_frame" src="%(url)s"/>
                        <iframe id="dynamic_frame" t-attf-src="%(url)s"/>
                        <iframe id="own_frame" src="/contactus"/>
                    </div>
                </t>
            </t>""" % {'url': VIDEO_URL},
        })
        cls.env['website.page'].create({
            'name': "Cookie content test",
            'type': 'qweb',
            'key': 'myndaris_cookie_consent.page_content_test',
            'url': '/cookie-consent-content-test',
            'is_published': True,
            'arch': """<t t-name="myndaris_cookie_consent.page_content_test">
                <t t-call="website.layout">
                    <div id="wrap">
                        <script id="module_script" src="https://unknown.example.net/module.js"/>
                        <section class="s_embed_code text-center">
                            <div class="s_embed_code_embedded container o_not_editable">
                                <script id="unknown_script" async="" src="https://unknown.example.net/x.js"/>
                                <script id="necessary_script" data-cookie-category="necessary"
                                        src="https://unknown.example.net/y.js"/>
                                <script id="inline_script">fbq("track", "Lead")</script>
                                <script id="own_script">openMenu()</script>
                            </div>
                        </section>
                        <div id="html_field" t-field="website.custom_code_footer"/>
                    </div>
                </t>
            </t>""",
        })
        cls.env['website.page'].create({
            'name': "Cookie category test",
            'type': 'qweb',
            'key': 'myndaris_cookie_consent.page_category_test',
            'url': '/cookie-consent-category-test',
            'is_published': True,
            'arch': """<t t-name="myndaris_cookie_consent.page_category_test">
                <t t-call="website.layout">
                    <div id="wrap">
                        <script id="necessary_script" data-cookie-category="necessary" src="%(script_url)s"/>
                        <iframe id="necessary_frame" data-cookie-category="necessary" src="%(url)s"/>
                        <iframe id="statistics_frame" data-cookie-category="statistics" src="%(url)s"/>
                        <iframe id="plain_frame" src="%(url)s"/>
                    </div>
                </t>
            </t>""" % {'url': VIDEO_URL, 'script_url': SCRIPT_URL},
        })
        cls.Consent = cls.env['myndaris.cookie.consent']
        cls.Consent.search([]).unlink()

    def fetch_proxy(self, url):
        # The addresses of other websites get an empty answer: the tests do not leave this computer.
        return self.make_fetch_proxy_response('')

    def _get_page(self, url='/cookie-consent-test'):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def _get_element(self, page, element_id):
        element, = page.xpath("//*[@id='%s']" % element_id)
        return element

    def _get_config(self, page):
        return json.loads(self._get_element(page, 'myndaris_cookie_consent_head').get('data-config'))

    def test_nothing_loads_before_the_answer(self):
        page = self._get_page()
        for element_id in ('static_frame', 'dynamic_frame'):
            frame = self._get_element(page, element_id)
            self.assertEqual(frame.get('src'), 'about:blank')
            self.assertEqual(frame.get('data-mcc-src'), VIDEO_URL)
            self.assertEqual(frame.get('data-mcc-category'), 'marketing')
        self.assertFalse(page.xpath("//*[@data-need-cookies-approval]"), "Odoo must not block anything by itself")
        self.assertTrue(self._get_element(page, 'own_frame').get('src').endswith('/contactus'))

        analytics = self._get_element(page, 'tracking_code')
        self.assertEqual(analytics.get('type'), 'text/plain')
        self.assertEqual(analytics.get('data-mcc-category'), 'statistics')
        self.assertFalse(analytics.get('src'))
        self.assertFalse(page.xpath("//script[@id='tracking_code_config']"))
        # Written by Odoo: it only adds the key to a list, that is used if the script loads.
        self.assertTrue(page.xpath("//script[not(@id)][contains(., 'gtag(') and contains(., 'G-TEST')]"))
        self.assertTrue(self._get_config(page)['block'])

        self.assertEqual(self._get_element(page, 'pixel').get('type'), 'text/plain')
        self.assertIsNone(self._get_element(page, 'menu').get('type'))
        self.assertTrue(page.xpath("//meta[@name='my-check']"))

    def test_google_tag_manager(self):
        """ The script written by Odoo adds another one, that the browser blocks with these rules. """
        self.websites.google_analytics_key = 'GTM-TEST'
        page = self._get_page()
        self.assertFalse(page.xpath("//script[@id='tracking_code_config']"))
        script = self._get_element(page, 'tracking_code')
        self.assertIn('https://www.googletagmanager.com/gtm.js', script.text)
        self.assertIn(['googletagmanager.com', '', 'statistics'], self._get_config(page)['rules'])

    def test_scripts_pasted_in_the_content(self):
        """ The code that the users paste is checked as the custom code of the website. """
        self.websites.write({
            'cookie_consent_block_unknown': True,
            'custom_code_footer': '<p>A</p><script src="https://unknown.example.net/z.js"></script>',
        })
        page = self._get_page('/cookie-consent-content-test')
        script = self._get_element(page, 'unknown_script')
        self.assertFalse(script.get('src'))
        self.assertEqual(script.get('type'), 'text/plain')
        self.assertEqual(script.get('data-mcc-src'), 'https://unknown.example.net/x.js')
        self.assertEqual(script.get('data-mcc-category'), 'marketing')
        self.assertEqual(self._get_element(page, 'inline_script').get('data-mcc-category'), 'marketing')
        self.assertEqual(
            self._get_element(page, 'necessary_script').get('src'), 'https://unknown.example.net/y.js')
        self.assertIsNone(self._get_element(page, 'own_script').get('type'))
        self.assertEqual(
            self._get_element(page, 'module_script').get('src'), 'https://unknown.example.net/module.js',
            "The scripts of other modules must keep working")
        script, = page.xpath("//*[@id='html_field']//script")
        self.assertFalse(script.get('src'))
        self.assertEqual(script.get('data-mcc-category'), 'marketing')

        self.websites.cookie_consent_block_unknown = False
        page = self._get_page('/cookie-consent-content-test')
        self.assertEqual(self._get_element(page, 'unknown_script').get('src'), 'https://unknown.example.net/x.js')
        self.assertEqual(self._get_element(page, 'inline_script').get('data-mcc-category'), 'marketing')

    def test_category_attribute(self):
        """ The owner of the website can decide the category of an element, also if its address is in the list. """
        page = self._get_page('/cookie-consent-category-test')
        self.assertEqual(self._get_element(page, 'necessary_script').get('src'), SCRIPT_URL)
        self.assertEqual(self._get_element(page, 'necessary_frame').get('src'), VIDEO_URL)
        frame = self._get_element(page, 'statistics_frame')
        self.assertEqual(frame.get('src'), 'about:blank')
        self.assertEqual(frame.get('data-mcc-category'), 'statistics')
        self.assertEqual(frame.get('data-cookie-category'), 'statistics', "The browser has to read it too")

    def test_category_attribute_in_the_browser(self):
        self.browser_js(
            '/cookie-consent-category-test', CATEGORY_ATTRIBUTE_CODE,
            ready='window.myndarisCookieConsent && document.readyState === "complete"')

    def test_head_script_address(self):
        """ Browsers keep the static files for a week: the address has to change with the file. """
        script = self._get_element(self._get_page(), 'myndaris_cookie_consent_head')
        self.assertRegex(script.get('src'), r'/consent_head\.js\?v=[0-9a-f]{12}$')
        self.assertEqual(self.url_open(script.get('src')).status_code, 200)

    def test_head_script_goes_first(self):
        # The first one of Odoo has data for search engines, and it is not run.
        script = self._get_page().xpath("//script[not(@type='application/ld+json')]")[0]
        self.assertEqual(script.get('id'), 'myndaris_cookie_consent_head')
        self.assertIsNone(script.get('defer'))

    def test_banner(self):
        page = self._get_page()
        self.assertFalse(page.xpath("//*[@id='website_cookies_bar']"), "The bar of Odoo must be hidden")
        self.assertFalse(page.xpath("//script[contains(@src, 'cookie_watcher')]"))
        self.assertFalse(
            page.xpath("//*[contains(@class, 'o_cookies_bar_toggle')]"), "The link to open the bar of Odoo too")
        banner, = page.xpath("//section[contains(@class, 'o_mcc_banner')]")
        self.assertIsNotNone(banner.get('hidden'), "Only the browser knows if there is an answer")
        self.assertEqual(self._get_element(page, 'o_mcc_title').text_content(), "Cookies <b>here</b>")
        accept, = banner.xpath(".//button[@data-mcc-action='accept']")
        reject, = banner.xpath(".//button[@data-mcc-action='reject']")
        self.assertEqual(accept.get('class'), reject.get('class'))
        switches = page.xpath("//input[@data-category]")
        self.assertEqual(
            [switch.get('data-category') for switch in switches], ['preferences', 'statistics', 'marketing'])
        self.assertFalse([switch for switch in switches if switch.get('checked') is not None])
        self.assertIn("Google Analytics", page.xpath("//dialog")[0].text_content())
        self.assertTrue(page.xpath("//footer//button[contains(@class, 'o_mcc_open')]"))

    def test_credit_link(self):
        """ It is only shown if the owner of the website turns it on. """
        def get_links():
            return self._get_page().xpath("//a[contains(@href, 'myndaris.com')]")

        self.assertNotIn("Powered by Myndaris", self.url_open('/cookie-consent-test').text)
        self.assertFalse(get_links())

        self.websites.cookie_consent_credit = True
        link, = get_links()
        self.assertEqual(link.text_content(), "Powered by Myndaris")
        self.assertEqual(link.get('href'), 'https://myndaris.com/')
        self.assertEqual(link.get('target'), '_blank')
        self.assertEqual(link.get('rel'), 'nofollow noopener')
        self.assertTrue(link.xpath("ancestor::section[contains(@class, 'o_mcc_banner')]"))

        self.websites.cookie_consent_credit = False
        self.assertFalse(get_links())
        self.websites.write({'cookie_consent_credit': True, 'cookie_consent_enabled': False})
        self.assertFalse(get_links(), "Without the banner there is no link")

    def test_page_does_not_depend_on_the_answer(self):
        """ The compiled templates are the same for all the visitors. """
        for website in self.websites:
            self.opener.cookies['myndaris_cc_%s' % website.id] = '%s.111.%d.%s' % (
                website.cookie_consent_version, time.time(), CONSENT_ID)
        frame = self._get_element(self._get_page(), 'static_frame')
        self.assertEqual(frame.get('src'), 'about:blank')

    def test_compiled_templates_follow_the_changes(self):
        """ Odoo keeps the compiled code of the templates while their text does not change. """
        def get_category(element_id):
            return self._get_element(self._get_page(), element_id).get('data-mcc-category')

        youtube = self.env.ref('myndaris_cookie_consent.cookie_service_youtube')
        for category in ('marketing', 'statistics', 'preferences'):
            youtube.category = category
            self.assertEqual(get_category('static_frame'), category)
            self.assertEqual(get_category('dynamic_frame'), category)
        youtube.active = False
        self.assertEqual(get_category('static_frame'), 'marketing', "It is an unknown website now")
        self.websites.cookie_consent_block_unknown = False
        frame = self._get_element(self._get_page(), 'static_frame')
        self.assertEqual(frame.get('src'), VIDEO_URL)
        self.assertIsNone(frame.get('data-mcc-category'))

    def test_pages_follow_the_changes(self):
        def get_panel():
            return self._get_page().xpath("//dialog")[0].text_content()

        service = self.env['myndaris.cookie.service'].create({
            'name': "First name", 'category': 'marketing', 'domains': 'stats.example.net', 'is_listed': True})
        self.assertIn("First name", get_panel())
        service.name = "Second name"
        self.assertIn("Second name", get_panel())
        # As the window to translate a text does.
        service.update_field_translations('name', {'en_US': "Third name"})
        self.assertIn("Third name", get_panel())
        service.unlink()
        self.assertNotIn("Third name", get_panel())

        version = self._get_config(self._get_page())['version']
        self.websites._cookie_consent_ask_again()
        self.assertGreater(self._get_config(self._get_page())['version'], version)
        for website in self.websites:
            website.update_field_translations('cookie_consent_title', {'en_US': "Another title"})
        self.assertEqual(self._get_element(self._get_page(), 'o_mcc_title').text_content(), "Another title")

    def test_editors_are_not_blocked(self):
        """ They save the page as they see it. """
        self.authenticate('admin', 'admin')
        page = self._get_page()
        self.assertEqual(self._get_element(page, 'static_frame').get('src'), VIDEO_URL)
        self.assertIsNone(self._get_element(page, 'pixel').get('type'))
        self.assertFalse(self._get_config(page)['block'])

    def test_disabled(self):
        self.websites.cookie_consent_enabled = False
        page = self._get_page()
        self.assertFalse(page.xpath("//*[contains(@class, 'o_mcc')]"))
        self.assertFalse(page.xpath("//script[@id='myndaris_cookie_consent_head']"))
        self.assertTrue(page.xpath("//*[@id='website_cookies_bar']"), "The bar of Odoo must come back")
        self.assertTrue(
            page.xpath("//*[contains(@class, 'o_cookies_bar_toggle')]"), "And its link in the footer")
        self.assertTrue(page.xpath("//script[@id='tracking_code_config']"))
        self.assertIsNone(self._get_element(page, 'pixel').get('type'))

    def _save(self, **params):
        version = self._get_config(self._get_page())['version']
        return self.make_jsonrpc_request('/myndaris_cookie_consent/save', {
            'action': 'custom',
            'categories': ['statistics'],
            'consent_id': CONSENT_ID,
            'version': version,
            **params,
        })

    def test_save(self):
        self.assertTrue(self._save(categories=['statistics', 'other']))
        consent = self.Consent.search([])
        self.assertEqual(len(consent), 1)
        self.assertEqual(consent.consent_ref, CONSENT_ID)
        self.assertEqual(consent.action, 'custom')
        self.assertTrue(consent.statistics)
        self.assertFalse(consent.preferences or consent.marketing)
        cookie = self.opener.cookies.get('myndaris_cc_%s' % consent.website_id.id)
        self.assertRegex(cookie, r'^%s\.010\.\d{10}\.%s$' % (consent.version, CONSENT_ID))

    def test_save_without_record(self):
        self.websites.cookie_consent_log = False
        self.assertTrue(self._save())
        self.assertFalse(self.Consent.search([]))

    def test_save_too_many_times(self):
        """ The answer is still valid for the visitor. """
        self.patch(main, 'get_client_key', lambda _address: '8.8.8.8/32')
        self.patch(cookie_consent, 'client_limiter', RateLimiter(1, period=10 ** 9))
        self.patch(cookie_consent, 'warning_limiter', RateLimiter(0))
        self.assertTrue(self._save())
        self.assertTrue(self._save())
        self.assertEqual(self.Consent.search_count([]), 1)

    def test_save_wrong_values(self):
        for params in (
            {'action': 'other'},
            {'categories': 'statistics'},
            {'categories': None},
            {'consent_id': 'x' * 32},
            {'consent_id': 5},
            {'version': 999},
        ):
            self.assertFalse(self._save(**params), params)
        self.assertFalse(self.Consent.search([]))

    def test_campaign_cookies(self):
        """ Odoo saves the campaign of the visit in optional cookies: they need the marketing category. """
        # Read from the header: the domain of the cookie has a port in the tests and the client can ignore it.
        cookie_re = r'odoo_utm_source=[^;]*;.*?Max-Age=%s\b'
        response = self.url_open('/cookie-consent-test?utm_source=test')
        self.assertRegex(response.headers.get('Set-Cookie', ''), cookie_re % 0)
        # consent_head.js saves them if the visitor accepts in that page.
        config = self._get_config(html.fromstring(response.content))
        self.assertEqual(config['campaignCookies']['utm_source'], 'odoo_utm_source')
        self._save(action='accept', categories=['preferences', 'statistics', 'marketing'])
        response = self.url_open('/cookie-consent-test?utm_source=test')
        self.assertRegex(response.headers.get('Set-Cookie', ''), cookie_re % (31 * 24 * 3600))
