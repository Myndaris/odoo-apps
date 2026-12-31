import hashlib
import ipaddress
import secrets

from babel.numbers import format_decimal, format_percent
from markupsafe import Markup

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.osv import expression
from odoo.tools import consteq, hmac
from odoo.tools.misc import babel_locale_parse, format_date, format_time, get_lang

SALT_PARAMETER = 'myndaris_poll.salt'
MARK_MAX_LENGTH = 200


class MyndarisPoll(models.Model):
    _name = 'myndaris.poll'
    _description = "Website Poll"
    _inherit = ['website.seo.metadata', 'website.published.multi.mixin']
    _order = 'id desc'

    name = fields.Char("Question", required=True, translate=True)
    description = fields.Text("Introduction", translate=True, help="Optional text below the question.")
    option_ids = fields.One2many('myndaris.poll.option', 'poll_id', string="Answers", copy=True)
    multiple = fields.Boolean(
        "Several answers",
        help="Let each visitor choose more than one answer. It cannot be changed once there are votes.")
    max_choices = fields.Integer("Maximum answers", help="0 means that there is no maximum.")
    date_open = fields.Datetime("Opens on", copy=False, help="Leave it empty to open the poll right away.")
    date_close = fields.Datetime(
        "Closes on", copy=False,
        help="Leave it empty to close it by hand. The link between the votes and the browsers of the "
             "voters is deleted 30 days after the poll closes, so it is kept while the poll is open.")
    state = fields.Selection(
        [('scheduled', "Not open yet"), ('open', "Open"), ('closed', "Closed")],
        string="Status", compute='_compute_state', search='_search_state')
    results_visibility = fields.Selection(
        [
            ('always', "Always, also before voting"),
            ('voted', "After voting"),
            ('closed', "When the poll closes"),
            ('never', "Never"),
        ],
        string="Show results", required=True, default='voted',
        help="With \"After voting\", everybody can see them once the poll is closed.")
    show_votes = fields.Boolean(
        "Show the number of votes", default=True,
        help="If it is off, visitors only see the percentages.")
    refresh_interval = fields.Selection(
        [
            ('5', "Every 5 seconds"),
            ('15', "Every 15 seconds"),
            ('60', "Every minute"),
            ('0', "No"),
        ],
        string="Refresh the results live", required=True, default='15',
        help="How often the results change by themselves on the pages that are open. Choose \"Every "
             "minute\" if thousands of people are going to have them open at the same time.")
    allow_change = fields.Boolean(
        "Let visitors change their vote", help="While the poll is open and with the same browser.")
    one_per_device = fields.Boolean(
        "One vote per device and day", default=True,
        help="Besides the mark kept in the browser, a second vote on the same day from the same "
             "internet connection and the same type of browser is refused. Switch it off if many "
             "people share the connection and have the same device: a classroom, an office, an event "
             "or a very popular poll with many votes from mobile phones.")
    connection_limit = fields.Integer(
        "Votes per hour from the same connection", default=30,
        help="It stops automatic voting. 0 means that there is no limit.")
    embed_enabled = fields.Boolean(
        "Show it on other websites",
        help="Get a piece of code to show this poll on any other website.")
    embed_code = fields.Char("Embed code", compute='_compute_embed_code')
    vote_ids = fields.One2many('myndaris.poll.vote', 'poll_id', string="Votes")
    vote_count = fields.Integer("Number of voters", compute='_compute_vote_count')

    # === COMPUTES AND CONSTRAINTS === #

    @api.depends('name', 'seo_name')
    def _compute_website_url(self):
        super()._compute_website_url()
        for poll in self:
            if poll.id:
                poll.website_url = '/poll/%s' % self.env['ir.http']._slug(poll)

    @api.depends('name', 'seo_name', 'website_id', 'option_ids.image_512')
    def _compute_embed_code(self):
        for poll in self:
            if not poll.id:
                poll.embed_code = False
                continue
            count = len(poll.option_ids)
            # Enough for the results, which are taller than the form.
            if poll._has_images():
                height = 440 + (290 if count in (2, 4) else 200) * ((count + 1) // 2)
            else:
                height = 440 + 72 * count
            poll.embed_code = Markup(
                '<iframe src="%s" title="%s" width="100%%" height="%s" loading="lazy" '
                'style="border: 0; max-width: 640px;"></iframe>'
            ) % (f'{poll.get_base_url()}{poll.website_url}/embed', poll.name or '', height)

    @api.depends('vote_ids')
    def _compute_vote_count(self):
        counts = dict(self.env['myndaris.poll.vote']._read_group(
            [('poll_id', 'in', self.ids)], ['poll_id'], ['__count']))
        for poll in self:
            poll.vote_count = counts.get(poll._origin, 0)

    @api.depends('date_open', 'date_close')
    def _compute_state(self):
        now = fields.Datetime.now()
        for poll in self:
            if poll.date_close and poll.date_close <= now:
                poll.state = 'closed'
            elif poll.date_open and poll.date_open > now:
                poll.state = 'scheduled'
            else:
                poll.state = 'open'

    def _search_state(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            raise UserError(_("This search is not supported."))
        now = fields.Datetime.now()
        not_closed = ['|', ('date_close', '=', False), ('date_close', '>', now)]
        domains = {
            'closed': [('date_close', '<=', now)],
            'scheduled': expression.AND([not_closed, [('date_open', '>', now)]]),
            'open': expression.AND([not_closed, ['|', ('date_open', '=', False), ('date_open', '<=', now)]]),
        }
        states = set(value) if isinstance(value, (list, tuple, set)) else {value}
        if operator in expression.NEGATIVE_TERM_OPERATORS:
            states = set(domains) - states
        return expression.OR([domains[state] for state in domains if state in states])

    @api.constrains('date_open', 'date_close')
    def _check_dates(self):
        for poll in self:
            if poll.date_open and poll.date_close and poll.date_close <= poll.date_open:
                raise ValidationError(_("The poll must close after it opens."))

    @api.constrains('max_choices', 'connection_limit')
    def _check_limits(self):
        if any(poll.max_choices < 0 or poll.connection_limit < 0 for poll in self):
            raise ValidationError(_("The limits of the poll cannot be negative."))

    @api.constrains('is_published', 'option_ids')
    def _check_options(self):
        if any(poll.is_published and len(poll.option_ids) < 2 for poll in self):
            raise ValidationError(_("Write at least two answers before publishing the poll."))

    def write(self, vals):
        if 'multiple' in vals:
            changed = self.filtered(lambda poll: poll.multiple != bool(vals['multiple']))
            # sudo: the message does not depend on who can read the votes.
            if self.env['myndaris.poll.vote'].sudo().search_count([('poll_id', 'in', changed.ids)], limit=1):
                raise UserError(_(
                    "\"Several answers\" cannot be changed once there are votes. Reset the votes of the "
                    "poll first, or duplicate the poll."))
        return super().write(vals)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for poll, vals in zip(self, vals_list):
                vals['name'] = _("%s (copy)", poll.name)
        return vals_list

    def _default_website_meta(self):
        meta = super()._default_website_meta()
        if self.description:
            meta['default_meta_description'] = self.description
            meta['default_opengraph']['og:description'] = self.description
        return meta

    def _has_images(self):
        # Only the size of each picture is asked for, so that the files are not read.
        return any(self.option_ids.with_context(bin_size=True).mapped('image_512'))

    # === ACTIONS === #

    def action_view_votes(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('myndaris_poll.poll_vote_action')
        action['domain'] = [('poll_id', '=', self.id)]
        action['display_name'] = self.name
        return action

    def action_close(self):
        self.filtered(lambda poll: poll.state != 'closed').date_close = fields.Datetime.now()

    def action_reset_votes(self):
        self.vote_ids.unlink()

    def action_export_results(self):
        return self._get_export_action('results')

    def action_export_votes(self):
        return self._get_export_action('votes')

    def _get_export_action(self, content):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/myndaris_poll/{self.id}/{content}.csv',
            'target': 'download',
        }

    @api.model
    def create_from_editor(self, question, website_id):
        """ Create a poll from the website editor, ready to vote. Its answers can be changed later.

        It is published right away, so if there are several websites it is only for the one being
        edited. The access rules refuse the websites of other companies.
        """
        has_several_websites = self.env['website'].search_count([], limit=2) > 1
        return self.create({
            'name': question,
            'option_ids': [fields.Command.create({'name': name}) for name in (_("Yes"), _("No"))],
            'website_id': has_several_websites and website_id,
            'is_published': True,
        }).id

    # === RESULTS === #

    def _get_results(self):
        """ Count the votes.

        :return: the number of voters, and a dict with the votes and the percentage (an integer) of
            each answer. If only one answer can be chosen the percentages add up to 100. If there can
            be several, they are the percentage of voters who chose each one.
        """
        self.ensure_one()
        # sudo: only the totals are used, and the visitors have no access to the votes.
        Vote = self.env['myndaris.poll.vote'].sudo()
        # While the poll is being edited in its form, the votes are those of the saved records.
        domain = [('poll_id', 'in', self.ids)]
        voters = Vote.search_count(domain)
        counts = {option.id: count for option, count in Vote._read_group(domain, ['option_ids'], ['__count'])}
        votes = {option.id: counts.get(option._origin.id, 0) for option in self.option_ids}
        if not voters:
            return 0, {option_id: (0, 0) for option_id in votes}
        if self.multiple:
            percentages = {option_id: round(100 * count / voters) for option_id, count in votes.items()}
        else:
            percentages = {option_id: 100 * count // voters for option_id, count in votes.items()}
            # The units lost when rounding down go to the answers that lost the most.
            missing = max(0, 100 - sum(percentages.values()))
            for option_id in sorted(votes, key=lambda key: -(100 * votes[key] % voters))[:missing]:
                percentages[option_id] += 1
        return voters, {option_id: (votes[option_id], percentages[option_id]) for option_id in votes}

    # === VOTES === #

    def _get_vote_model(self):
        """ The votes, always as the system user: if a user of the database votes, their name must not
        be kept as the author of the vote. """
        return self.env['myndaris.poll.vote'].with_user(SUPERUSER_ID)

    def _sign_mark(self, nonce):
        # sudo: to read the secret of the database.
        return hmac(self.env(su=True), 'myndaris_poll_mark', (self.id, nonce))

    def _create_mark(self):
        """ Return a random mark for a browser. The signature prevents making up marks. """
        nonce = secrets.token_urlsafe(24)
        return f'{nonce}.{self._sign_mark(nonce)}'

    def _hash_mark(self, mark):
        """ Return what is stored of a mark, or False if this poll did not give it. """
        if not isinstance(mark, str) or len(mark) > MARK_MAX_LENGTH or not mark.isascii():
            return False
        nonce, _separator, signature = mark.partition('.')
        if not nonce or not consteq(signature, self._sign_mark(nonce)):
            return False
        return hashlib.sha256(nonce.encode()).hexdigest()

    def _find_vote(self, mark):
        mark_hash = self._hash_mark(mark)
        Vote = self._get_vote_model()
        return Vote.search([('poll_id', '=', self.id), ('mark_hash', '=', mark_hash)], limit=1) if mark_hash else Vote

    @api.model
    def _get_salt(self, create=False):
        """ Return the random secret of today (UTC), or False if there is none yet.

        The codes calculated with it cannot be compared with those of another day. Once it is
        replaced, nobody can find out their addresses by trying them all. Until then, somebody with
        access to the database could.
        """
        # sudo: visitors cannot read the parameters.
        parameters = self.env['ir.config_parameter'].sudo()
        day, _separator, salt = (parameters.get_param(SALT_PARAMETER) or '').partition(':')
        today = str(fields.Datetime.now().date())
        if day == today and salt:
            return salt
        if not create:
            return False
        salt = secrets.token_hex(32)
        parameters.set_param(SALT_PARAMETER, f'{today}:{salt}')
        return salt

    @api.model
    def _forget_old_salt(self):
        if not self._get_salt():
            self.env['ir.config_parameter'].sudo().set_param(SALT_PARAMETER, '-')

    def _get_visitor_keys(self, address, user_agent, create_salt=False):
        """ Return a code for the device and another for the connection of the visitor.

        They are different for each poll and day, and they do not contain the address: see `_get_salt`.
        Both are False if the address is not known or there are no codes yet today.
        """
        self.ensure_one()
        try:
            ip = ipaddress.ip_address(address or '')
        except ValueError:
            return False, False
        ip = getattr(ip, 'ipv4_mapped', None) or ip
        if ip.version == 6:
            # A single connection has all the addresses of a /64 network.
            ip = ipaddress.ip_network((ip, 64), strict=False)
        salt = self._get_salt(create=create_salt)
        if not salt:
            return False, False
        return tuple(
            hmac(self.env, 'myndaris_poll_visitor', (self.id, str(ip), *extra), secret=salt)
            for extra in [(user_agent or '',), ()]
        )

    def _is_device_used(self, address, user_agent):
        if not self.one_per_device:
            return False
        device_key = self._get_visitor_keys(address, user_agent)[0]
        return bool(device_key) and bool(self._get_vote_model().search_count(
            [('poll_id', '=', self.id), ('device_key', '=', device_key)], limit=1))

    def _cast_vote(self, mark, option_ids, address=False, user_agent=''):
        """ Register or change the vote of a visitor.

        :return: False, or a text for the visitor with the reason why the vote was refused.
        """
        self.ensure_one()
        if self.state != 'open' or not self.is_published:
            return _("This poll is not open.")
        mark_hash = self._hash_mark(mark)
        if not mark_hash:
            return _("Your vote could not be checked. Please reload the page and try again.")
        if not isinstance(option_ids, list) or any(type(option_id) is not int for option_id in option_ids):
            option_ids = []
        options = self.option_ids.filtered(lambda option: option.id in option_ids)
        if not options or len(options) != len(set(option_ids)):
            return _("Please choose an answer.")
        max_choices = self.max_choices if self.multiple else 1
        if max_choices and len(options) > max_choices:
            return _("Please choose %s answers at most.", max_choices) if self.multiple \
                else _("Please choose only one answer.")

        Vote = self._get_vote_model()
        vote = self._find_vote(mark)
        if vote:
            if vote.option_ids != options:
                if not self.allow_change:
                    return _("You have already voted in this poll.")
                vote.option_ids = options
            return False

        device_key, connection_key = self._get_visitor_keys(address, user_agent, create_salt=True)
        if self._is_device_used(address, user_agent):
            return _("A vote from this device, or from a similar one on the same connection, has already "
                     "been counted today.")
        if self.connection_limit and connection_key and Vote.search_count([
            ('poll_id', '=', self.id),
            ('connection_key', '=', connection_key),
            ('create_date', '>', fields.Datetime.subtract(fields.Datetime.now(), hours=1)),
        ], limit=self.connection_limit) >= self.connection_limit:
            return _("There are too many votes from your internet connection. Please try again later.")
        Vote.create({
            'poll_id': self.id,
            'option_ids': [fields.Command.set(options.ids)],
            'mark_hash': mark_hash,
            'device_key': self.one_per_device and device_key,
            'connection_key': bool(self.connection_limit) and connection_key,
        })
        return False

    # === PUBLIC PAGES === #

    def _is_visible_on(self, website):
        """ Return whether the visitors of the website can see the poll. """
        self.ensure_one()
        return self.is_published and (not self.website_id or self.website_id == website)

    def _get_visitor_values(self, mark=False, address=False, user_agent='', is_page=False):
        """ Return what a visitor can see of the poll: the values of the template `poll_content`.

        The results are only included if the visitor can see them.
        """
        self.ensure_one()
        vote = self._find_vote(mark)
        is_open = self.state == 'open'
        has_voted = bool(vote) or (is_open and self._is_device_used(address, user_agent))
        can_vote = is_open and not has_voted
        show_results = self.state != 'scheduled' and {
            'always': True,
            'voted': has_voted or not is_open,
            'closed': not is_open,
            'never': False,
        }[self.results_visibility]
        locale = babel_locale_parse(get_lang(self.env).code)
        voters, results = self._get_results() if show_results else (0, {})
        best = max((votes for votes, _percentage in results.values()), default=0)
        now = fields.Datetime.now()
        next_change = min((date for date in (self.date_open, self.date_close) if date and date > now), default=False)
        if self.multiple and self.max_choices:
            hint = _("You can choose up to %s answers.", self.max_choices)
        else:
            hint = _("You can choose several answers.") if self.multiple else False
        return {
            'poll': self,
            'is_page': is_page,
            'vote': vote,
            'has_voted': has_voted,
            'can_vote': can_vote,
            'can_change': is_open and bool(vote) and self.allow_change,
            'show_results': show_results,
            'has_images': self._has_images(),
            'hint': hint,
            'empty_text': _("Please choose an answer."),
            'offline_text': _("Your vote could not be sent. Please check your connection and try again."),
            'dates': {
                name: {
                    'iso': fields.Datetime.to_string(self[name]).replace(' ', 'T') + 'Z',
                    'text': '%s, %s (UTC)' % (
                        format_date(self.env, self[name].date(), date_format='long'),
                        format_time(self.env, self[name], tz='UTC', time_format='short'),
                    ),
                }
                for name in ('date_open', 'date_close') if self[name]
            },
            'results': [
                {
                    'id': option.id,
                    'percentage': results[option.id][1],
                    'percentage_text': format_percent(results[option.id][1] / 100, locale=locale),
                    'votes_text': self._get_votes_text(results[option.id][0], locale) if self.show_votes else '',
                    'is_best': bool(best) and results[option.id][0] == best,
                }
                for option in self.option_ids
            ] if show_results else [],
            'total_text': self._get_total_text(voters, locale) if show_results and self.show_votes else '',
            'live': int(self.refresh_interval) if show_results and is_open else 0,
            # One second later, when the poll has already opened or closed.
            'change_in': int((next_change - now).total_seconds()) + 1 if next_change else 0,
        }

    @api.model
    def _get_votes_text(self, votes, locale):
        if votes == 1:
            return _("1 vote")
        return _("%s votes", format_decimal(votes, locale=locale))

    def _get_total_text(self, voters, locale):
        if not self.multiple:
            if voters == 1:
                return _("1 vote in total")
            return _("%s votes in total", format_decimal(voters, locale=locale))
        if voters == 1:
            return _("1 person has voted. The percentages are of voters.")
        return _("%s people have voted. The percentages are of voters.", format_decimal(voters, locale=locale))
