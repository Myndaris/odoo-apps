from datetime import timedelta
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from .common import PollMixin


@tagged('-at_install', 'post_install')
class TestPoll(PollMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.poll = cls._create_poll()
        cls.editor = new_test_user(
            cls.env, login='poll_editor', groups='base.group_user,website.group_website_restricted_editor')

    def test_one_vote_per_mark(self):
        mark = self.poll._create_mark()
        self.assertFalse(self._vote(self.poll, 'Lemon', mark=mark))
        self.assertFalse(self._vote(self.poll, 'Lemon', mark=mark), "Sending the same vote again is harmless")
        self.assertTrue(self._vote(self.poll, 'Walnut', mark=mark))
        self.assertEqual(self.poll.vote_count, 1)
        self.assertEqual(self.poll.vote_ids.option_ids.name, 'Lemon')
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.poll.vote_ids.copy({'mark_hash': self.poll._hash_mark(mark)})

    def test_change_vote(self):
        self.poll.allow_change = True
        mark = self.poll._create_mark()
        self._vote(self.poll, 'Lemon', mark=mark)
        self.assertFalse(self._vote(self.poll, 'Walnut', mark=mark))
        self.assertEqual(self.poll.vote_count, 1)
        self.assertEqual(self.poll.vote_ids.option_ids.name, 'Walnut')

    def test_marks_cannot_be_made_up(self):
        other = self._create_poll()
        mark = self.poll._create_mark()
        for false_mark in (
            other._create_mark(), 'abc.def', 'x' + mark, mark + 'x', '', 'ñ.ñ', None, 5, ['a'], 'a' * 5000,
        ):
            self.assertTrue(self._vote(self.poll, 'Lemon', mark=false_mark or 'none'))
            self.assertFalse(self.poll._hash_mark(false_mark))
        self.assertFalse(self.poll.vote_count)

    def test_wrong_answers(self):
        other = self._create_poll()
        lemon, carrot, _walnut = self.poll.option_ids.ids
        for option_ids in ([], [lemon, carrot], [other.option_ids[0].id], [lemon, 0], 'abc', None, [str(lemon)], [True], [[lemon]]):
            self.assertTrue(self.poll._cast_vote(self.poll._create_mark(), option_ids), option_ids)
        self.assertFalse(self.poll.vote_count)
        self.poll.write({'multiple': True, 'max_choices': 2})
        self.assertFalse(self._vote(self.poll, 'Lemon', 'Carrot'))
        self.assertTrue(self._vote(self.poll, 'Lemon', 'Carrot', 'Walnut'))
        self.poll.max_choices = 0
        self.assertFalse(self._vote(self.poll, 'Lemon', 'Carrot', 'Walnut'))

    def test_percentages(self):
        self.assertEqual(set(self.poll._get_results()[1].values()), {(0, 0)})
        for name in ('Lemon', 'Carrot', 'Walnut'):
            self._vote(self.poll, name)
        self.assertEqual(sorted(self.poll.option_ids.mapped('percentage')), [33, 33, 34])
        for _index in range(4):
            self._vote(self.poll, 'Lemon')
        # 5, 1 and 1 of 7: 71.4, 14.3 and 14.3
        self.assertEqual(self.poll.option_ids.mapped('vote_count'), [5, 1, 1])
        self.assertEqual(self.poll.option_ids.mapped('percentage'), [72, 14, 14])

    def test_percentages_of_voters(self):
        self.poll.multiple = True
        self._vote(self.poll, 'Lemon', 'Carrot')
        self._vote(self.poll, 'Lemon')
        self.assertEqual(self.poll.option_ids.mapped('percentage'), [100, 50, 0])

    def test_several_answers_cannot_change_with_votes(self):
        self.poll.multiple = True
        self._vote(self.poll, 'Lemon', 'Carrot')
        with self.assertRaises(UserError):
            self.poll.multiple = False
        self.poll.write({'multiple': True, 'max_choices': 2})
        self.poll.action_reset_votes()
        self.poll.multiple = False

    def test_form(self):
        """ The form also counts the votes of the answers that are not saved yet. """
        self._vote(self.poll, 'Lemon')
        Poll = self.env['myndaris.poll'].with_user(self.editor)
        with self.assertNoLogs('odoo', 'WARNING'):
            with Form(Poll) as form:
                form.name = "Which bread is next?"
                for name in ('Rye', 'Wheat'):
                    with form.option_ids.new() as line:
                        line.name = name
            with Form(Poll.browse(self.poll.id)) as form, form.option_ids.new() as line:
                line.name = 'Apple'
        self.assertEqual(Poll.search([], limit=1).option_ids.mapped('name'), ['Rye', 'Wheat'])
        self.assertEqual(self.poll.option_ids.mapped('percentage'), [100, 0, 0, 0])

    def test_dates(self):
        now = fields.Datetime.now()
        self.assertEqual(self.poll.state, 'open')
        for expected, values in {
            'scheduled': {'date_open': now + timedelta(days=1)},
            'closed': {'date_open': False, 'date_close': now - timedelta(seconds=1)},
            'open': {'date_open': now - timedelta(days=1), 'date_close': now + timedelta(days=1)},
        }.items():
            self.poll.write({'date_open': False, 'date_close': False})
            self.poll.write(values)
            self.assertEqual(self.poll.state, expected)
            self.assertEqual(bool(self._vote(self.poll, 'Lemon')), expected != 'open')
            for state in ('scheduled', 'open', 'closed'):
                found = self.env['myndaris.poll'].search([('state', '=', state)])
                self.assertEqual(self.poll in found, state == expected)
        with self.assertRaises(ValidationError):
            self.poll.date_close = now - timedelta(days=2)
        self.poll.action_close()
        self.assertEqual(self.poll.state, 'closed')

    def test_when_results_are_shown(self):
        now = fields.Datetime.now()
        mark = self.poll._create_mark()
        self._vote(self.poll, 'Lemon', mark=mark)
        cases = {
            # visibility: before voting, after voting, once closed
            'always': (True, True, True),
            'voted': (False, True, True),
            'closed': (False, False, True),
            'never': (False, False, False),
        }
        for visibility, expected in cases.items():
            self.poll.write({'results_visibility': visibility, 'date_close': False})
            before = self.poll._get_visitor_values(self.poll._create_mark())
            after = self.poll._get_visitor_values(mark)
            self.poll.date_close = now - timedelta(seconds=1)
            closed = self.poll._get_visitor_values()
            self.assertEqual(tuple(values['show_results'] for values in (before, after, closed)), expected)
            for values in (before, after, closed):
                self.assertEqual(bool(values['results']), values['show_results'])
                self.assertEqual(bool(values['total_text']), values['show_results'])

    def test_one_vote_per_device(self):
        visitor = {'address': '203.0.113.7', 'user_agent': 'Phone'}
        self.assertFalse(self._vote(self.poll, 'Lemon', **visitor))
        self.assertTrue(self._vote(self.poll, 'Lemon', **visitor), "Another mark, but the same device")
        self.assertTrue(self.poll._get_visitor_values(False, **visitor)['has_voted'])
        self.assertFalse(self.poll._get_visitor_values(False, '203.0.113.8', 'Phone')['has_voted'])
        self.assertFalse(self._vote(self.poll, 'Lemon', address='203.0.113.7', user_agent='Computer'))
        self.assertFalse(self._vote(self._create_poll(), 'Lemon', **visitor), "Each poll is separate")
        self.poll.one_per_device = False
        self.assertFalse(self._vote(self.poll, 'Lemon', **visitor))
        self.assertFalse(self._vote(self.poll, 'Lemon', **visitor))

    def test_connection_limit(self):
        self.poll.connection_limit = 2
        for index in range(2):
            self.assertFalse(self._vote(self.poll, 'Lemon', address='2001:db8::1', user_agent=str(index)))
        self.assertTrue(self._vote(self.poll, 'Lemon', address='2001:db8::ffff', user_agent='3'), "Same IPv6 network")
        self.assertFalse(self._vote(self.poll, 'Lemon', address='2001:db8:0:1::1', user_agent='3'))
        self.assertFalse(self._vote(self.poll, 'Lemon', address=False), "Unknown addresses are not counted")
        self.poll.connection_limit = 0
        self.assertFalse(self._vote(self.poll, 'Lemon', address='2001:db8::1', user_agent='4'))

    def test_nothing_identifies_the_voter(self):
        voter = new_test_user(self.env, login='poll_voter', groups='base.group_user')
        self.poll.with_user(voter).sudo()._cast_vote(
            self.poll._create_mark(), self.poll.option_ids[0].ids, '203.0.113.7', 'Phone')
        vote = self.poll.vote_ids
        self.assertNotEqual(vote.create_uid, voter)
        self.assertNotEqual(vote.write_uid, voter)
        self.env.flush_all()
        self.env.cr.execute("SELECT * FROM myndaris_poll_vote WHERE id = %s", [vote.id])
        row = str(self.env.cr.dictfetchone())
        self.assertNotIn('203.0.113.7', row)
        self.assertNotIn('Phone', row)

    def test_visitor_codes_are_deleted(self):
        visitor = {'address': '203.0.113.7', 'user_agent': 'Phone'}
        self._vote(self.poll, 'Lemon', **visitor)
        vote = self.poll.vote_ids.sudo()
        salt = self.poll._get_salt()
        self.assertTrue(salt)
        self.env['myndaris.poll.vote']._gc_visitor_data()
        self.assertTrue(vote.device_key and vote.connection_key, "They are kept on the day of the vote")
        tomorrow = fields.Datetime.now() + timedelta(days=1)
        with patch.object(fields.Datetime, 'now', lambda *args: tomorrow):
            self.assertFalse(self.poll._get_salt())
            self.env['myndaris.poll.vote']._gc_visitor_data()
            self.assertFalse(vote.device_key or vote.connection_key)
            self.assertTrue(vote.mark_hash)
            self.assertFalse(self._vote(self.poll, 'Lemon', **visitor), "Another day")
            self.assertNotEqual(self.poll._get_salt(), salt)
        self.poll.date_close = fields.Datetime.now() - timedelta(days=31)
        self.env['myndaris.poll.vote']._gc_visitor_data()
        self.assertFalse(vote.mark_hash)
        self.assertEqual(self.poll.vote_count, 2, "The votes are not deleted")

    def test_options(self):
        with self.assertRaises(ValidationError):
            self._create_poll(options=['Only one'])
        draft = self._create_poll(options=[], is_published=False)
        with self.assertRaises(ValidationError):
            draft.is_published = True
        self._vote(self.poll, 'Lemon')
        with self.assertRaises(UserError):
            self.poll.option_ids = [Command.delete(self.poll.option_ids[0].id)]
        self.poll.option_ids = [Command.delete(self.poll.option_ids[1].id)]
        self.poll.action_reset_votes()
        self.assertFalse(self.poll.vote_count)
        self.poll.unlink()

    def test_copy(self):
        self._vote(self.poll, 'Lemon')
        copy = self.poll.copy()
        self.assertEqual(copy.option_ids.mapped('name'), self.poll.option_ids.mapped('name'))
        self.assertFalse(copy.vote_count or copy.is_published)

    def test_access(self):
        self._vote(self.poll, 'Lemon')
        poll = self.poll.with_user(self.editor)
        self.assertEqual(poll.vote_count, 1)
        poll.name = "New question"
        with self.assertRaises(AccessError):
            self.env['myndaris.poll.vote'].with_user(self.editor).create({'poll_id': poll.id})
        with self.assertRaises(AccessError):
            poll.vote_ids.option_ids = False
        with self.assertRaises(AccessError):
            poll.vote_ids.read(['mark_hash'])
        poll.action_reset_votes()
        self.assertFalse(poll.vote_count)
        for groups in ('base.group_user', 'base.group_portal', 'base.group_public'):
            user = new_test_user(self.env, login=f'poll_{groups}', groups=groups)
            for record in (self.poll, self.poll.option_ids):
                with self.assertRaises(AccessError):
                    record.with_user(user).read(['name'])

    def test_access_of_other_companies(self):
        company = self.env['res.company'].create({'name': "Other company"})
        website = self.env['website'].create({'name': "Other website", 'company_id': company.id})
        other = self._create_poll(website_id=website.id)
        self._vote(other, 'Lemon')
        for record in (other, other.option_ids, other.vote_ids):
            self.assertFalse(record.with_user(self.editor).has_access('read'))
        Poll = self.env['myndaris.poll'].with_user(self.editor)
        self.assertNotIn(other, Poll.search([]))
        self.assertIn(self.poll, Poll.search([]))

    def test_create_from_editor(self):
        Poll = self.env['myndaris.poll'].with_user(self.editor)
        website = self.env['website'].search([], limit=1)
        poll = Poll.browse(Poll.create_from_editor("Do you like it?", website.id))
        self.assertTrue(poll.is_published)
        self.assertEqual(len(poll.option_ids), 2)

        company = self.env['res.company'].create({'name': "Other company"})
        other = self.env['website'].create({'name': "Other website", 'company_id': company.id})
        poll = Poll.browse(Poll.create_from_editor("And this one?", website.id))
        self.assertEqual(poll.website_id, website, "It must not be published on all the websites")
        with self.assertRaises(AccessError):
            Poll.create_from_editor("Is it ours?", other.id)

    def test_embed_code(self):
        self.poll.name = 'Is it "good" & <b>new</b>?'
        self.assertIn(f'{self.poll.website_url}/embed"', self.poll.embed_code)
        self.assertNotIn('<b>', self.poll.embed_code)
