from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged

from .common import QuickOrderCase


@tagged('post_install', '-at_install')
class TestQuickOrderCustomer(QuickOrderCase):

    def save(self, name, *lines, **params):
        return self.ask('list/save', name=name, lines=self.get_lines(*lines), **params)

    def get_names(self, answer):
        return [order_list['name'] for order_list in answer['lists']]

    def test_save_open_and_replace(self):
        self.sign_in(self.anna)
        answer = self.save('  Weekly   order ', ('DESK-01', 2), ('NOTHING', 1), ('LAMP-22', '3'))
        self.assertEqual(self.get_names(answer), ["Weekly order"])
        order_list = self.env['myndaris.quick.order.list'].browse(answer['lists'][0]['id'])
        self.assertEqual(order_list.partner_id, self.anna.partner_id)
        self.assertEqual(
            [(line.product_id, line.quantity) for line in order_list.line_ids], [(self.desk, 2), (self.lamp, 3)])
        order_list.last_used_date = '2020-01-01'
        lines = self.ask('list/open', list_id=order_list.id)['lines']
        self.assertEqual([(line['product']['id'], line['quantity']) for line in lines],
                         [(self.desk.id, 2), (self.lamp.id, 3)])
        self.assertEqual(order_list.last_used_date, fields.Date.context_today(self.anna))
        # The same name is only replaced if the customer says so.
        self.assertTrue(self.save('weekly order', ('CHAIR-5', 1))['exists'])
        self.assertEqual(len(order_list.line_ids), 2)
        self.assertEqual(self.get_names(self.save('weekly order', ('CHAIR-5', 1), replace=True)), ["weekly order"])
        self.assertEqual(order_list.line_ids.product_id, self.chair)
        self.assertIn('error', self.save('', ('CHAIR-5', 1)))
        self.assertIn('error', self.save('Empty', ('NOTHING', 1)))
        # The characters of the searches are only characters.
        for name in ('Weekly\\', 'week%', 'weekly_order'):
            self.assertIn(name, self.get_names(self.save(name, ('CHAIR-5', 1))))
            self.assertTrue(self.save(name, ('CHAIR-5', 1))['exists'])

    def test_replacing_a_shared_list_does_not_hide_it(self):
        self.sign_in(self.anna)
        self.save('Weekly', ('DESK-01', 1), is_shared=True)
        answer = self.save('Weekly', ('LAMP-22', 2), replace=True)
        self.assertEqual([order_list['is_shared'] for order_list in answer['lists']], [True])
        self.save('Private', ('DESK-01', 1))
        self.sign_in(self.ben)
        answer = self.ask('customer')
        self.assertEqual(self.get_names(answer), ['Weekly'])
        line, = self.ask('list/open', list_id=answer['lists'][0]['id'])['lines']
        self.assertEqual(line['product']['id'], self.lamp.id)

    def test_shared_lists(self):
        self.sign_in(self.anna)
        private = self.save('Private', ('DESK-01', 1))['lists'][0]['id']
        answer = self.save('For all', ('LAMP-22', 1), is_shared=True)
        self.assertTrue(answer['can_share'])
        shared = next(order_list['id'] for order_list in answer['lists'] if order_list['name'] == 'For all')
        # A colleague orders the shared one, but does not change it.
        self.sign_in(self.ben)
        answer = self.ask('customer')
        self.assertEqual(self.get_names(answer), ['For all'])
        self.assertEqual((answer['lists'][0]['is_mine'], answer['lists'][0]['owner']), (False, 'Anna'))
        self.assertEqual(len(self.ask('list/open', list_id=shared)['lines']), 1)
        self.assertIn('error', self.ask('list/open', list_id=private))
        self.assertIn('error', self.ask('list/change', list_id=shared, name='Mine'))
        self.ask('list/delete', list_id=shared)
        # Another company does not even know that they exist.
        self.sign_in(self.stranger)
        answer = self.ask('customer')
        self.assertFalse(answer['lists'] or answer['can_share'])
        for list_id in (shared, private):
            self.assertEqual(self.ask('list/open', list_id=list_id), self.ask('list/open', list_id=2 ** 31 - 1))
            self.assertIn('error', self.ask('list/change', list_id=list_id, is_shared=True))
            self.ask('list/delete', list_id=list_id)
        lists = self.env['myndaris.quick.order.list'].browse([private, shared])
        self.assertEqual(lists.exists().mapped('name'), ['Private', 'For all'])
        # Its owner does.
        self.sign_in(self.anna)
        self.ask('list/change', list_id=shared, is_shared=False, name='Only mine')
        self.assertEqual((lists[1].name, lists[1].is_shared), ('Only mine', False))
        self.assertEqual(self.get_names(self.ask('list/delete', list_id=private)), ['Only mine'])

    def test_rights_of_the_lists(self):
        private, shared, other = self.env['myndaris.quick.order.list'].create([
            {'name': name, 'partner_id': partner.id, 'is_shared': is_shared, 'website_id': self.website.id,
             'line_ids': [Command.create({'product_id': self.desk.id, 'quantity': 2})]}
            for name, partner, is_shared in (
                ('Private', self.anna.partner_id, False), ('Shared', self.anna.partner_id, True),
                ('Other', self.stranger.partner_id, True))])
        everything = private | shared | other
        OrderList = self.env['myndaris.quick.order.list']
        for user, visible in ((self.anna, private | shared), (self.ben, shared), (self.stranger, other)):
            lists = OrderList.with_user(user).search([('id', 'in', everything.ids)])
            self.assertEqual(lists, visible)
            self.assertEqual(
                OrderList.line_ids.with_user(user).search([('list_id', 'in', everything.ids)]), visible.line_ids)
            for change in (lambda lists=lists: lists.write({'name': 'X'}), lists.unlink,
                           lambda lists=lists: lists.line_ids.write({'quantity': 9})):
                with self.assertRaises(AccessError):
                    change()
        salesman = new_test_user(
            self.env, login='quick_order_salesman', groups='base.group_user,sales_team.group_sale_salesman')
        self.assertEqual(OrderList.with_user(salesman).search([('id', 'in', everything.ids)]), everything)
        everything.with_user(salesman).write({'name': 'Prepared'})
        with self.assertRaises(AccessError):
            OrderList.with_user(self.website.user_id).search([])

    def test_list_prepared_by_the_sales_team(self):
        order_list = self.env['myndaris.quick.order.list'].create({
            'name': "Start of the season", 'partner_id': self.company.id, 'website_id': self.website.id,
            'line_ids': [Command.create({'product_id': self.chair.id, 'quantity': 6})]})
        self.assertTrue(order_list.is_shared)
        self.assertEqual(order_list.line_count, 1)
        self.sign_in(self.ben)
        self.assertEqual(self.get_names(self.ask('customer')), ["Start of the season"])
        self.assertEqual(self.ask('list/open', list_id=order_list.id)['lines'][0]['quantity'], 6)
        self.assertEqual(len(order_list.copy().line_ids), 1)

    def test_website_of_the_lists(self):
        """ The website of the company or, if it does not have one, that of another company of the employee. """
        OrderList = self.env['myndaris.quick.order.list']
        company = self.website.company_id
        branch = self.env['res.company'].create({'name': "Without a shop"})
        for companies in (company, branch | company):
            order_list = OrderList.with_context(allowed_company_ids=companies.ids).create({
                'name': "Monthly", 'partner_id': self.company.id})
            self.assertEqual(order_list.company_id, company)
        # With two shops, each company has its own.
        website = self.env['website'].create({'name': "Shop of the branch", 'company_id': branch.id})
        order_list = OrderList.with_context(allowed_company_ids=(branch | company).ids).create({
            'name': "Monthly", 'partner_id': self.company.id})
        self.assertEqual(order_list.website_id, website)

    def test_hidden_product_of_a_list(self):
        self.sign_in(self.anna)
        list_id = self.save('Weekly', ('DESK-01', 2), ('LAMP-22', 1))['lists'][0]['id']
        self.desk.write({'is_published': False, 'name': "New secret name"})
        desk, lamp = self.ask('list/open', list_id=list_id)['lines']
        self.assertEqual((desk['status'], desk['product'], lamp['status']), ('not_found', False, 'ok'))
        self.assertIn("Oak desk", desk['text'])

    def test_unused_lists_are_deleted(self):
        today = fields.Date.today()
        old, recent = self.env['myndaris.quick.order.list'].create([
            {'name': name, 'partner_id': self.anna.partner_id.id, 'website_id': self.website.id,
             'last_used_date': today - timedelta(days=days)} for name, days in (('Old', 400), ('Recent', 300))])
        self.website.myndaris_quick_order_list_months = 0
        self.env['myndaris.quick.order.list']._gc_unused_lists()
        self.assertTrue(old.exists())
        self.website.myndaris_quick_order_list_months = 12
        self.env['myndaris.quick.order.list']._gc_unused_lists()
        self.assertEqual((old | recent).exists(), recent)

    def _create_order(self, partner, days, lines, confirm=True):
        order = self.env['sale.order'].create({
            'partner_id': partner.id, 'company_id': self.website.company_id.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': quantity})
                           for product, quantity in lines]})
        if confirm:
            order.action_confirm()
        order.date_order = fields.Datetime.now() - timedelta(days=days)

    def test_usual_products(self):
        hidden = self._create_product("Old model", 'OLD', 5)
        self._create_order(self.anna.partner_id, 40, [(self.lamp, 4), (hidden, 1)])
        self._create_order(self.anna.partner_id, 10, [(self.lamp, 6), (self.desk, 1)])
        self._create_order(self.anna.partner_id, 5, [(self.chair, 9)], confirm=False)
        self._create_order(self.stranger.partner_id, 1, [(self.chair, 2)])
        hidden.is_published = False
        self.sign_in(self.anna)
        products = self.ask('customer')['products']
        self.assertEqual([(product['id'], product['quantity'], product['times']) for product in products],
                         [(self.lamp.id, 6, 2), (self.desk.id, 1, 1)])
        self.sign_in(self.stranger)
        self.assertEqual([product['id'] for product in self.ask('customer')['products']], [self.chair.id])
