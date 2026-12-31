from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from ..models import cookie_consent
from ..tools import RateLimiter, find_rule

CONSENT_ID = 'ab' * 16


@tagged('-at_install', 'post_install')
class TestCookieConsent(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env.ref('base.default_website').with_context(lang='en_US')
        cls.website.write({
            'cookie_consent_enabled': True,
            'cookie_consent_preferences': True,
            'cookie_consent_statistics': True,
            'cookie_consent_marketing': True,
            'cookie_consent_block_unknown': True,
            'cookie_consent_google_advanced': False,
            'custom_code_head': False,
            'custom_code_footer': False,
            'google_analytics_key': False,
            'plausible_shared_key': False,
        })
        cls.Service = cls.env['myndaris.cookie.service']
        cls.Consent = cls.env['myndaris.cookie.consent']

    def _classify(self, url, tag='script'):
        return self.website._cookie_consent_classify(tag, {'src': url})

    def _record(self, **kwargs):
        return self.Consent.create({
            'website_id': self.website.id, 'consent_ref': CONSENT_ID, 'action': 'accept', **kwargs})

    def test_default_services(self):
        self.assertEqual(self._classify('https://www.googletagmanager.com/gtag/js?id=G-1'), 'statistics')
        self.assertEqual(self._classify('https://www.googletagmanager.com/gtm.js?id=GTM-1'), 'statistics')
        self.assertEqual(self._classify('https://www.googletagmanager.com/gtag/js?id=AW-1'), 'marketing')
        self.assertEqual(self._classify('https://www.googletagmanager.com/gtag/js?id=DC-1'), 'marketing')
        self.assertEqual(self._classify('https://connect.facebook.net/en_US/fbevents.js'), 'marketing')
        self.assertFalse(self._classify('https://js.stripe.com/v3/'))
        self.assertFalse(self._classify('https://www.recaptcha.net/recaptcha/api.js'))
        self.assertFalse(self._classify('/web/assets/x.js'))

    def test_unknown_websites(self):
        url = 'https://unknown.example.net/x'
        self.assertFalse(self._classify(url), "The scripts of other modules must keep working")
        self.assertEqual(self._classify(url, 'iframe'), 'marketing')
        self.website.cookie_consent_block_unknown = False
        self.assertFalse(self._classify(url, 'iframe'))

    def test_changes_of_services(self):
        """ The rules are cached: they must follow the changes of the services. """
        url = 'https://stats.example.net/x.js'
        self.assertFalse(self._classify(url))
        service = self.Service.create({'name': "Stats", 'category': 'statistics', 'domains': 'example.net'})
        self.assertEqual(self._classify(url), 'statistics')
        service.category = 'marketing'
        self.assertEqual(self._classify(url), 'marketing')
        service.active = False
        self.assertFalse(self._classify(url))
        with self.assertRaises(ValidationError):
            service.domains = 'not valid'

    def test_service_of_another_website(self):
        other = self.env['website'].create({'name': "Other"})
        self.Service.create({
            'name': "Stats", 'category': 'statistics', 'domains': 'example.net', 'website_id': other.id})
        self.assertFalse(self._classify('https://example.net/x.js'))
        self.assertEqual(
            other._cookie_consent_classify('script', {'src': 'https://example.net/x.js'}), 'statistics')

    def test_blocked_domains_of_odoo(self):
        self.website.custom_blocked_third_party_domains = '# example.org\nexample.net'
        self.assertEqual(self._classify('https://a.example.net/x.js'), 'marketing')
        self.assertFalse(self._classify('https://a.example.org/x.js'), "This line is a comment")

    def test_block_key(self):
        """ Odoo compiles the templates again when this key changes. """
        website = self.website.with_user(self.env.ref('base.public_user'))
        service = self.Service.create({'name': "Stats", 'category': 'statistics', 'domains': 'example.net'})
        keys = [website._cookie_consent_get_block_key()]
        self.assertTrue(keys[0])
        self.assertEqual(website._cookie_consent_get_block_key(), keys[0])
        for record, vals in (
            (service, {'category': 'marketing'}),
            (service, {'keywords': 'stats('}),
            (self.website, {'cookie_consent_block_unknown': False}),
            (self.website, {'cookie_consent_google_advanced': True}),
            (self.website, {'domain': 'https://shop.example.com'}),
        ):
            record.write(vals)
            key = website._cookie_consent_get_block_key()
            self.assertNotIn(key, keys, vals)
            keys.append(key)
        self.assertFalse(
            self.website.with_user(self.env.ref('base.user_admin'))._cookie_consent_get_block_key(),
            "Nothing is blocked for the people who edit the website")

    def test_video_services_of_the_editor(self):
        """ Videos that the website editor can insert. """
        for url, category in (
            ('https://www.youtube.com/embed/abc', 'marketing'),
            ('https://player.vimeo.com/video/1', 'statistics'),
            ('https://www.dailymotion.com/embed/video/abc', 'marketing'),
            ('https://drive.google.com/file/d/abc/preview', 'marketing'),
            ('https://player.twitch.tv/?video=1&parent=example.com', 'marketing'),
            ('https://www.loom.com/embed/abc', 'statistics'),
        ):
            rule = find_rule(url, self.website._cookie_consent_get_rules()[0])
            self.assertEqual(rule and rule[2], category, url)

    def test_google_advanced_mode(self):
        self.website.cookie_consent_google_advanced = True
        self.assertFalse(self._classify('https://www.googletagmanager.com/gtag/js?id=G-1'))
        self.assertFalse(self._classify('https://www.googletagmanager.com/gtag/js?id=AW-1'))
        self.assertEqual(self._classify('https://www.google-analytics.com/analytics.js'), 'statistics')

    def test_detected_ads(self):
        self.website.custom_code_head = '<script src="https://www.googletagmanager.com/gtag/js?id=AW-1"></script>'
        self.assertEqual(
            self.website._cookie_consent_get_detected_services(),
            tuple(self.env.ref('myndaris_cookie_consent.cookie_service_google_ads').ids))

    def test_campaign_cookies_are_declared(self):
        marketing = next(
            category for category in self.website._cookie_consent_get_banner_values()['categories']
            if category['name'] == 'marketing')
        self.assertIn(self.env.ref('myndaris_cookie_consent.cookie_service_campaigns'), marketing['services'])

    def test_detected_services(self):
        self.website.write({
            'google_analytics_key': 'G-TEST',
            'custom_code_footer': '<script>fbq("init", "1")</script>',
        })
        self.assertCountEqual(self.website._cookie_consent_get_detected_services(), (
            self.env.ref('myndaris_cookie_consent.cookie_service_google_analytics')
            | self.env.ref('myndaris_cookie_consent.cookie_service_meta')).ids)
        self.website.write({'google_analytics_key': 'UA-TEST', 'custom_code_footer': False})
        self.assertFalse(self.website._cookie_consent_get_detected_services(), "Odoo does not load these keys")
        self.website.google_analytics_key = 'GTM-TEST'
        self.assertEqual(
            self.website._cookie_consent_get_detected_services(),
            tuple(self.env.ref('myndaris_cookie_consent.cookie_service_google_analytics').ids))

    def test_custom_code(self):
        """ The custom code is blocked with the rules of this module, and not with those of Odoo. """
        website = self.website.with_user(self.env.ref('base.public_user'))
        code = '<script src="https://www.googletagmanager.com/gtag/js?id=G-1"></script><p>A</p>'
        blocked = website._control_third_party_trackers_in_html(code)
        self.assertIn('data-mcc-category="statistics"', blocked)
        self.assertTrue(blocked.endswith('></script><p>A</p>'))
        self.assertFalse(website._control_third_party_trackers_in_html(False))
        self.assertEqual(
            self.website.with_user(self.env.ref('base.user_admin'))._control_third_party_trackers_in_html(code), code,
            "Nothing is blocked for the people who edit the website")

    def test_ask_again(self):
        version = self.website.cookie_consent_version
        self.website.cookie_consent_marketing = False
        self.assertEqual(self.website.cookie_consent_version, version, "Nothing new to ask")
        self.website.cookie_consent_marketing = True
        self.assertEqual(self.website.cookie_consent_version, version + 1)
        self.website.cookie_consent_marketing = True
        self.assertEqual(self.website.cookie_consent_version, version + 1)

    def test_bar_of_odoo_is_not_changed(self):
        """ Its page and its settings have to be there if this module is uninstalled. """
        self.website.cookies_bar = True
        self.website.cookie_consent_enabled = False
        self.website.cookie_consent_enabled = True
        self.assertTrue(self.website.cookies_bar)
        self.assertEqual(self.website._cookie_consent_get_policy_url(), '/cookie-policy')

    def test_policy_page(self):
        self.website.cookies_bar = False
        self.env['website.page'].search([('url', '=', '/cookie-policy')]).unlink()
        self.assertFalse(self.website._cookie_consent_get_policy_url())
        page = self.env['website.page'].create({
            'name': "Privacy",
            'type': 'qweb',
            'key': 'myndaris_cookie_consent.policy_test',
            'arch': '<div>Privacy</div>',
            'url': '/privacy',
            'website_id': self.website.id,
            'is_published': True,
        })
        self.website.write({'cookies_bar': True, 'cookie_policy_id': page.id})
        self.assertEqual(self.website._cookie_consent_get_policy_url(), '/privacy')
        page.is_published = False
        self.assertFalse(self.website._cookie_consent_get_policy_url(), "Visitors cannot open it")
        self.website.cookie_consent_policy_url = '/legal'
        self.assertEqual(self.website._cookie_consent_get_policy_url(), '/legal')

    def test_credit_is_chosen_in_each_website(self):
        other_website = self.env['website'].create({'name': "Another website"})
        self.assertFalse(other_website.cookie_consent_credit, "It is off by default")
        self.env['res.config.settings'].create({'website_id': self.website.id, 'cookie_consent_credit': True})
        self.assertTrue(self.website.cookie_consent_credit)
        self.assertFalse(other_website.cookie_consent_credit)

    def test_wrong_settings(self):
        for vals in (
            {'cookie_consent_color': 'red'},
            {'cookie_consent_days': 0},
            {'cookie_consent_days': 500},
            {'cookie_consent_log_days': 0},
            {'cookie_consent_policy_url': 'javascript:alert(1)'},
            {'cookie_consent_policy_url': '//example.com'},
        ):
            with self.assertRaises(ValidationError), self.cr.savepoint():
                self.website.write(vals)

    def test_record_is_anonymous(self):
        self.assertFalse({'create_uid', 'write_uid'} & set(self.Consent._fields))
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.cr.savepoint():
            self.Consent.create({'consent_ref': CONSENT_ID, 'action': 'accept'})

    def _record_many(self, times, client=None):
        for _i in range(times):
            self.Consent._record_choice(self.website, CONSENT_ID, 'reject', [], 1, 'en_US', client=client)

    def test_limit_per_minute(self):
        self.patch(cookie_consent, 'MAX_PER_MINUTE', 2)
        self.patch(cookie_consent, 'warning_limiter', RateLimiter(1, period=10 ** 9))
        self.Consent.search([]).unlink()
        with self.assertLogs('odoo.addons.myndaris_cookie_consent.models.cookie_consent', 'WARNING') as logs:
            self._record_many(5)
        self.assertEqual(self.Consent.search_count([]), 2)
        self.assertEqual(len(logs.output), 1, "Only one warning a minute")

    def test_limit_per_client(self):
        """ Nobody can use up the records of the other visitors. """
        self.patch(cookie_consent, 'client_limiter', RateLimiter(2, period=10 ** 9))
        self.Consent.search([]).unlink()
        with mute_logger('odoo.addons.myndaris_cookie_consent.models.cookie_consent'):
            self._record_many(5, client='8.8.8.8/32')
            self._record_many(1, client='8.8.4.4/32')
            self._record_many(3)
        self.assertEqual(self.Consent.search_count([]), 6)

    def test_old_records_are_deleted(self):
        self.website.cookie_consent_log_days = 30
        self.Consent.search([]).unlink()
        old = self._record(date=fields.Datetime.now() - timedelta(days=31))
        recent = self._record(date=fields.Datetime.now() - timedelta(days=29))
        self.assertEqual(self.Consent._gc_old_consents(), (1, False))
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())

    def test_old_records_are_deleted_in_batches(self):
        """ Odoo calls the method again while it says that there are more records. """
        self.patch(cookie_consent, 'GC_LIMIT', 2)
        self.Consent.search([]).unlink()
        for _i in range(3):
            self._record(date=fields.Datetime.now() - timedelta(days=self.website.cookie_consent_log_days + 1))
        self.assertEqual(self.Consent._gc_old_consents(), (2, True))
        self.assertEqual(self.Consent._gc_old_consents(), (1, False))
        self.assertFalse(self.Consent.search([]))

    def test_access(self):
        consent = self._record()
        designer = new_test_user(self.env, 'cookie_designer', groups='website.group_website_designer')
        portal = new_test_user(self.env, 'cookie_portal', groups='base.group_portal')
        self.assertEqual(consent.with_user(designer).action, 'accept')
        with self.assertRaises(AccessError):
            consent.with_user(designer).action = 'reject'
        with self.assertRaises(AccessError):
            self.Consent.with_user(portal).search([])
        with self.assertRaises(AccessError):
            self.Service.with_user(portal).search([])
