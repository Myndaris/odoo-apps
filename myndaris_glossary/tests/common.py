class GlossaryMixin:
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['myndaris.glossary.term'].search([]).unlink()
        cls.taxes, cls.finance = cls.env['myndaris.glossary.category'].create([
            {'name': "Taxes", 'description': "What you pay and why."}, {'name': "Finance"}])
        cls.vat = cls._create_term(
            "Value added tax", "Tax that is added to the price.", synonyms="VAT, sales tax",
            category_ids=[(6, 0, cls.taxes.ids)])
        cls.base = cls._create_term(
            "Tax base", "Amount on which a tax is calculated.", category_ids=[(6, 0, cls.taxes.ids)],
            related_ids=[(6, 0, cls.vat.ids)])
        cls.cash = cls._create_term("Cash flow", "Money that comes in and goes out.", category_ids=[(6, 0, cls.finance.ids)])
        cls.draft = cls._create_term("Secret ratio", "Nobody can read this.", is_published=False)

    @classmethod
    def _create_term(cls, name, definition, **values):
        return cls.env['myndaris.glossary.term'].create({
            'name': name, 'definition': definition, 'is_published': True, **values})
