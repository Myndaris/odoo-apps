from odoo.fields import Command


class PollMixin:
    _test_user_groups = None

    @classmethod
    def _create_poll(cls, options=('Lemon', 'Carrot', 'Walnut'), **values):
        return cls.env['myndaris.poll'].create({
            'name': "Which cake is next?",
            'option_ids': [Command.create({'name': name}) for name in options],
            'is_published': True,
            **values,
        })

    @classmethod
    def _vote(cls, poll, *names, mark=None, address=False, user_agent='Browser'):
        """ Vote for the answers with these names. Return the error, if any. """
        options = poll.option_ids.filtered(lambda option: option.name in names)
        return poll._cast_vote(mark or poll._create_mark(), options.ids, address, user_agent)
