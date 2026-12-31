import base64
import csv
import io
from datetime import timedelta
from unittest.mock import patch

from lxml import html

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import BinaryBytes

from .common import PollMixin

PIXEL = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')


@tagged('-at_install', 'post_install')
class TestPollPublic(PollMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The requests of the tests come from the same address, with a browser that is not one.
        cls.poll = cls._create_poll(one_per_device=False, connection_limit=0)

    def _call(self, route, poll=None, headers=None, **params):
        return self.make_jsonrpc_request(
            f'/myndaris_poll/{route}', {'poll_id': (self.poll if poll is None else poll).id, **params},
            headers={'User-Agent': 'Mozilla/5.0', **(headers or {})})

    def _login_as_editor(self):
        new_test_user(
            self.env, login='poll_editor', password='poll_editor',
            groups='base.group_user,website.group_website_restricted_editor')
        self.authenticate('poll_editor', 'poll_editor')

    def _content(self, state):
        return html.fromstring('<div>%s</div>' % state['html'])

    def test_vote(self):
        self.poll.option_ids[0].name = "Lemon <b>cake</b>"
        state = self._call('state')
        self.assertFalse(state['is_mark_used'] or state['results'] or state['total_text'])
        content = self._content(state)
        self.assertEqual(len(content.xpath("//input[@type='radio']")), 3)
        self.assertIn("Lemon <b>cake</b>", content.text_content(), "The text must be escaped")
        self.assertNotIn('%', content.text_content(), "The results are hidden before voting")

        result = self._call('vote', mark=state['mark'], option_ids=self.poll.option_ids[0].ids)
        self.assertFalse(result['error'])
        self.assertTrue(result['is_mark_used'])
        self.assertEqual(result['results'][0]['percentage'], 100)
        self.assertEqual(result['total_text'], "1 vote in total")
        self.assertTrue(result['live'])
        self.assertFalse(self._content(result).xpath("//form"))
        self.assertEqual(self.poll.vote_count, 1)

        # The browser only gets the numbers if it already has the content.
        state = self._call('state', mark=result['mark'], known=result['key'])
        self.assertIs(state['html'], False)
        self.assertEqual(len(state['results']), 3)

        result = self._call('vote', mark=result['mark'], option_ids=self.poll.option_ids[1].ids)
        self.assertTrue(result['error'])
        self.assertEqual(self.poll.vote_count, 1)

    def test_votes_need_a_mark_and_a_browser(self):
        option_ids = self.poll.option_ids[0].ids
        self.assertTrue(self._call('vote', mark='abc', option_ids=option_ids)['error'])
        mark = self._call('state')['mark']
        bot = {'User-Agent': 'Googlebot/2.1'}
        self.assertTrue(self._call('vote', mark=mark, option_ids=option_ids, headers=bot)['error'])
        self.assertFalse(self.poll.vote_count)

    def test_votes_from_other_pages_are_refused(self):
        """ A form of another website can send neither JSON nor its content type. """
        for content_type in ('text/plain', 'application/x-www-form-urlencoded'):
            response = self.url_open(
                '/myndaris_poll/vote', data='{"params": {}}', headers={'Content-Type': content_type})
            self.assertGreaterEqual(response.status_code, 400)

    def test_same_device(self):
        self.poll.one_per_device = True
        mark = self._call('state')['mark']
        self._call('vote', mark=mark, option_ids=self.poll.option_ids[0].ids)
        if not self.poll.vote_ids.sudo().device_key:
            self.skipTest("The address of the tests is not known")
        state = self._call('state')
        self.assertFalse(self._content(state).xpath("//form"))
        self.assertIn("already been counted today", state['html'])
        self.assertTrue(self._content(self._call('state', is_preview=True)).xpath("//form"), "In the website editor")
        # Behind a web server that Odoo does not know, everybody has the same address: ignore it.
        state = self._call('state', headers={'X-Forwarded-For': '203.0.113.9'})
        self.assertTrue(self._content(state).xpath("//form"))

    def test_results_are_never_sent_if_hidden(self):
        self._vote(self.poll, 'Lemon')
        for visibility in ('voted', 'closed', 'never'):
            self.poll.results_visibility = visibility
            state = self._call('state')
            self.assertFalse(state['results'] or state['total_text'] or state['live'])
            self.assertFalse(self._content(state).xpath("//*[contains(@class, 'o_myndaris_poll_results')]"))
        self.poll.results_visibility = 'always'
        self.assertEqual(len(self._call('state')['results']), 3)
        self.poll.show_votes = False
        state = self._call('state')
        self.assertFalse(state['total_text'] or any(result['votes_text'] for result in state['results']))

    def test_changes_of_state(self):
        now = fields.Datetime.now()
        self.poll.date_open = now + timedelta(hours=1)
        state = self._call('state')
        self.assertTrue(3500 < state['change_in'] <= 3602)
        self.assertFalse(self._content(state).xpath("//form"))
        self.assertIn("Voting opens on", state['html'])
        self.assertEqual(state['html'].count("UTC"), 1)
        self.poll.write({'date_open': False, 'date_close': now - timedelta(hours=1)})
        state = self._call('state')
        self.assertFalse(state['change_in'] or state['live'])
        self.assertIn("This poll is closed", state['html'])

    def test_unpublished(self):
        self.poll.is_published = False
        mark = self.poll._create_mark()
        self.assertFalse(self._call('state')['html'])
        self.assertTrue(self._call('vote', mark=mark, option_ids=self.poll.option_ids[0].ids)['error'])
        self.assertEqual(self.url_open(self.poll.website_url).status_code, 404)
        self.assertFalse(self.poll.vote_count)
        self._login_as_editor()
        self.assertIn("Only you can see this poll", self._call('state')['html'])
        self.assertIn("choose a poll", self._call('state', poll=self.poll.browse())['html'])

    def test_other_website(self):
        self.poll.website_id = self.env['website'].create({'name': "Other website"})
        self.assertFalse(self._call('state')['html'])
        self.assertEqual(self.url_open(self.poll.website_url).status_code, 404)

    def test_created_in_the_editor_of_each_website(self):
        website = self.env['website'].search([], limit=1)
        other = self.env['website'].create({'name': "Other website"})
        Poll = self.env['myndaris.poll']
        here = Poll.browse(Poll.create_from_editor("Do you like it?", website.id))
        there = Poll.browse(Poll.create_from_editor("Do you like it?", other.id))
        sitemap = self.url_open('/sitemap.xml').text
        for poll, is_shown in ((here, True), (there, False)):
            self.assertEqual(bool(self._call('state', poll=poll)['html']), is_shown)
            self.assertEqual(self.url_open(poll.website_url).status_code, 200 if is_shown else 404)
            self.assertEqual(poll.website_url in sitemap, is_shown)

    def test_page(self):
        self.poll.description = "Tell us <i>your</i> favorite."
        response = self.url_open(self.poll.website_url)
        page = html.fromstring(response.content)
        self.assertEqual(page.xpath("//h1")[0].text_content().strip(), "Which cake is next?")
        self.assertEqual(page.xpath("//meta[@name='description']/@content"), ["Tell us <i>your</i> favorite."])
        self.assertTrue(page.xpath("//button[@type='submit'][@disabled]"), "Until the scripts are ready")
        self.assertFalse(self._content(self._call('state')).xpath("//button[@disabled]"))
        response = self.url_open(f'/poll/old-name-{self.poll.id}', allow_redirects=False)
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response.headers['Location'].endswith(self.poll.website_url))
        self.assertIn(self.poll.website_url, self.url_open('/sitemap.xml').text)

    def test_polls_that_do_not_exist(self):
        too_big = 10 ** 12
        for url in (
            '/poll/nothing', f'/poll/nothing-{too_big}', f'/poll/nothing-{too_big}/embed',
            f'/myndaris_poll/image/{too_big}',
        ):
            self.assertEqual(self.url_open(url).status_code, 404, url)
        for poll_id in (too_big, 0, -1):
            self.assertFalse(self._call('state', poll=self.poll.browse(poll_id))['html'])
            self.assertTrue(self._call('vote', poll=self.poll.browse(poll_id), mark='a', option_ids=[1])['error'])

    def test_embed(self):
        url = f'{self.poll.website_url}/embed'
        self.assertEqual(self.url_open(url).status_code, 404, "Off by default")
        self.poll.embed_enabled = True
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Content-Security-Policy'], 'frame-ancestors *')
        page = html.fromstring(response.content)
        self.assertTrue(page.xpath("//form"))
        fonts = [url for url in html.fromstring(self.url_open(self.poll.website_url).content).xpath(
            "//head/link[@rel='stylesheet']/@href") if 'font' in url]
        self.assertTrue(fonts)
        self.assertLessEqual(set(fonts), set(page.xpath("//head/link/@href")), "The fonts of the website")
        prefix = page.xpath("//@data-url-prefix")[0]
        self.assertTrue(self.make_jsonrpc_request(f'{prefix}/myndaris_poll/state', {'poll_id': self.poll.id})['html'])

    def test_credit(self):
        websites = self.env['website'].search([])
        self.poll.embed_enabled = True
        for enabled in (False, True):
            websites.myndaris_poll_credit = enabled
            for text in (
                self._call('state')['html'],
                self.url_open(self.poll.website_url).text,
                self.url_open(f'{self.poll.website_url}/embed').text,
            ):
                links = html.fromstring(text).xpath("//a[@href='https://myndaris.com/']")
                self.assertEqual(len(links), int(enabled))
                if enabled:
                    self.assertEqual(links[0].text_content(), "Powered by Myndaris")
                    self.assertEqual(links[0].get('rel'), 'nofollow noopener')

    def test_picture(self):
        option = self.poll.option_ids[0]
        self.assertEqual(self.url_open(f'/myndaris_poll/image/{option.id}').status_code, 404)
        option.image = BinaryBytes(PIXEL)
        self.env.invalidate_all()
        with patch.object(self.env.registry['ir.attachment'], '_file_read') as file_read:
            self.assertTrue(self.poll._get_visitor_values()['has_images'])
        file_read.assert_not_called()  # It would be done in each live refresh.
        response = self.url_open(f'/myndaris_poll/image/{option.id}?unique=1')
        self.assertEqual(response.content, option.image_512.content)
        self.assertIn(f'/myndaris_poll/image/{option.id}', self._call('state')['html'])
        self.poll.is_published = False
        self.assertEqual(self.url_open(f'/myndaris_poll/image/{option.id}').status_code, 404)

    def test_exports(self):
        self.poll.option_ids[0].name = '=1+1, "a"'
        self.poll._cast_vote(self.poll._create_mark(), self.poll.option_ids[0].ids)
        url = f'/myndaris_poll/{self.poll.id}'
        self.assertNotIn(b'1+1', self.url_open(f'{url}/results.csv').content, "Visitors have no access")
        new_test_user(self.env, login='poll_employee', password='poll_employee', groups='base.group_user')
        self.authenticate('poll_employee', 'poll_employee')
        self.assertEqual(self.url_open(f'{url}/results.csv').status_code, 404)
        self._login_as_editor()

        def read(name):
            text = self.url_open(f'{url}/{name}.csv').content.decode('utf-8-sig')
            return list(csv.reader(io.StringIO(text)))

        self.assertEqual(read('results')[:2], [["Answer", "Votes", "Percentage"], ["'=1+1, \"a\"", '1', '100']])
        votes = read('votes')
        self.assertEqual(len(votes), 2)
        self.assertEqual(votes[1][1:], ['1', '0', '0'])
