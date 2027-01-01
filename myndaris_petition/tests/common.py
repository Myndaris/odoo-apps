from unittest.mock import patch


class PetitionMixin:
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Signature = cls.env['myndaris.petition.signature']
        cls.website = cls.env['website'].search([], limit=1, order='id')
        cls.env['myndaris.petition'].search([]).unlink()
        cls.petition = cls.env['myndaris.petition'].create({
            'name': "Trees for the Main Square",
            'summary': "Shade for everybody.",
            'addressed_to': "The City Council",
            'organizer': "Green Neighbours",
            'goal': 10,
            'is_published': True,
        })

    def _send_form(self, email, petition=None, **values):
        """ Fill in the form as a visitor. Return the new signature, if there is one. """
        before = self.Signature.search([])
        self.Signature._create_signature(
            petition or self.petition, self.website, {'name': "Jane Doe Smith", 'email': email, **values})
        return self.Signature.search([]) - before

    def _sign(self, email, petition=None, **values):
        return self._send_form(email, petition, **values)._confirm({})

    def _get_mails(self, signature):
        return self.env['mail.mail'].search(
            [('model', '=', signature._name), ('res_id', 'in', signature.ids)], order='id')

    def _send_news(self):
        """ Run the scheduled action without saving each batch, which is not possible in a test. """
        News = self.env['myndaris.petition.news']
        with patch.object(type(News), '_save_progress', lambda news, done, remaining: True):
            News._cron_send_news()
