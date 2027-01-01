from odoo.tests import BaseCase, tagged

from ..tools.page_plan import GAP, GRID_VARIANTS, PAPERS, VARIANT_LINE, PagePlan, split_in_parts


@tagged('-at_install', 'post_install')
class TestPagePlan(BaseCase):

    def _groups(self, sizes, variants=0):
        number = 0
        groups = []
        for index, size in enumerate(sizes):
            entries = []
            for _position in range(size):
                number += 1
                entries.append({'product': number, 'variant': False, 'variants': variants if number % 3 == 0 else 0})
            groups.append({'name': f"Category {index}", 'entries': entries})
        return groups

    def test_products_are_never_cut(self):
        """Nothing leaves the page or touches the next block, and every product is printed once."""
        for layout in VARIANT_LINE:
            for paper in PAPERS:
                for variants in (0, 5, 45):
                    for page_per_category in (False, True):
                        with self.subTest(layout=layout, paper=paper, variants=variants, page_per_category=page_per_category):
                            plan = PagePlan(layout, paper, page_per_category, two_codes=page_per_category)
                            pages = plan.products(self._groups([1, 7, 20], variants))
                            pieces = []
                            for page in pages:
                                bottom = 0
                                for block in page['blocks']:
                                    self.assertGreaterEqual(block['y'], bottom)
                                    bottom = block['y'] + block['height']
                                    pieces += block.get('pieces', ())
                                self.assertLessEqual(bottom, plan.body_height)
                            self.assertEqual([piece['product'] for piece in pieces if not piece['start']], list(range(1, 29)))

    def test_cards_fit_in_the_page(self):
        for layout, columns in (('grid_2', 2), ('grid_3', 3), ('grid_4', 4)):
            plan = PagePlan(layout, 'a4')
            self.assertEqual(plan.columns, columns)
            self.assertLessEqual(plan.card_width * columns + GAP * (columns - 1), plan.body_width)

    def test_categories_on_new_pages(self):
        pages = PagePlan('grid_3', 'a4', page_per_category=True).products(self._groups([2, 2, 2]))
        self.assertEqual([page['opens'] for page in pages], [["Category 0"], ["Category 1"], ["Category 2"]])
        pages = PagePlan('grid_3', 'a4').products(self._groups([2, 2, 2]))
        self.assertEqual([page['opens'] for page in pages], [["Category 0", "Category 1", "Category 2"]])

    def test_long_tables_of_variants(self):
        """A table continues on another page, except in a small card, where it says how many are missing."""
        groups = [{'name': '', 'entries': [{'product': 1, 'variant': False, 'variants': 70}]}]
        for layout in ('list', 'sheet', 'price_list'):
            pages = PagePlan(layout, 'a4').products(groups)
            pieces = [piece for page in pages for block in page['blocks'] for piece in block.get('pieces', ())]
            self.assertEqual(pieces[0]['start'], 0)
            self.assertEqual(pieces[-1]['end'], 70)
            self.assertTrue(all(piece['end'] == following['start'] for piece, following in zip(pieces, pieces[1:])))
        piece = PagePlan('grid_3', 'a4').products(groups)[0]['blocks'][0]['pieces'][0]
        self.assertEqual(piece['end'] + piece['more'], 70)
        self.assertEqual(piece['end'], GRID_VARIANTS - 1)

    def test_parts(self):
        pages = [{'number': 0}] + PagePlan('grid_4', 'a4').products(self._groups([100])) + [{'number': 1}]
        parts = split_in_parts(pages, max_pages=3, max_photos=32)
        self.assertEqual([page for part in parts for page in part], pages)
        self.assertTrue(all(len(part) <= 3 for part in parts))
        self.assertTrue(all(sum(len(block['pieces']) for page in part for block in page.get('blocks', ()) if block['type'] == 'row') <= 32 for part in parts))
