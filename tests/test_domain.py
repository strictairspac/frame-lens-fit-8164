from unittest import TestCase

from app.domain.contracts import BASE_QUERY, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.geometry import Eye, diameter_for
from app.domain.workflow import apply


PUBLISHER = {'actor': 'supervisor', 'role': 'publisher', 'revision': 1, 'generation': 1}
VIEWER = dict(PUBLISHER, actor='demo-viewer', role='viewer')
STOCK = {'sku': 'LENS-65', 'store': 'north', 'count_revision': 9, 'qty': 1}
HOLD = {'hold': 'H-811', 'basket': 'FRAME-42:LENS-65', 'query': BASE_QUERY, 'frame_count_revision': 8,
        'lens_count_revision': 8}


def update(rows, changed):
    lookup = {row['id']: row for row in rows}
    lookup.update((row['id'], row) for row in changed)
    return list(lookup.values())


class OpticalTests(TestCase):
    def test_rounding_requires_enough_material_for_both_eyes(self):
        result = evaluate(BASE_QUERY, RECORDS, POLICY, VIEWER)['items'][0]
        self.assertEqual((result['right_min_diameter'], result['left_min_diameter']), (572, 576))
        self.assertNotEqual(result['right_min_diameter'], result['left_min_diameter'])

    def test_positive_cylinder_is_transposed_on_stock_comparison(self):
        values = Eye.parse({'pd': 305, 'height': 175, 'sphere': -175, 'cylinder': 50})
        self.assertEqual((values.sphere, values.cylinder), (-125, -50))

    def test_fitting_height_keeps_minimum_top_and_bottom_clearance(self):
        self.assertIsNone(diameter_for(RECORDS[0], Eye(310, 311, -125, -50), POLICY))

    def test_pair_cannot_mix_stores_or_count_single_lens_as_a_pair(self):
        result = evaluate(BASE_QUERY, RECORDS, POLICY, VIEWER)
        self.assertEqual([item['lens'] for item in result['items']], ['LENS-65', 'LENS-70'])
        self.assertEqual(result['excluded']['同柜镜坯不足两片'], 1)

    def test_sparse_count_changes_ranking_but_keeps_other_revision(self):
        modified = apply('count_stock', STOCK, RECORDS, POLICY, PUBLISHER)
        self.assertEqual(len(modified['changes']), 1)
        result = evaluate(BASE_QUERY, update(RECORDS, modified['changes']), POLICY, VIEWER)['items'][0]
        self.assertEqual((result['lens'], result['lens_count_revision']), ('LENS-70', 8))

    def test_duplicate_or_cross_store_inventory_update_rejected(self):
        for details in (dict(STOCK, count_revision=8), dict(STOCK, store='south')):
            with self.assertRaises(ValueError):
                apply('count_stock', details, RECORDS, POLICY, PUBLISHER)

    def test_holds_consume_lenses_in_pairs_and_cancel_restores_them(self):
        held = apply('hold_fit', HOLD, RECORDS, POLICY, VIEWER)
        rows = update(RECORDS, held['changes'])
        item = evaluate(BASE_QUERY, rows, POLICY, VIEWER)['items'][0]
        self.assertEqual(item['complete_baskets'], 1)
        cancelled = apply('cancel_hold', {'hold': 'H-811'}, rows, POLICY, VIEWER)
        self.assertEqual(evaluate(BASE_QUERY, update(rows, cancelled['changes']), POLICY, VIEWER)['items'][0]
                         ['complete_baskets'], 2)

    def test_inventory_shortage_is_reported_against_existing_reservations(self):
        held = apply('hold_fit', HOLD, RECORDS, POLICY, VIEWER)
        counted = apply('count_stock', STOCK, update(RECORDS, held['changes']), POLICY, PUBLISHER)
        self.assertEqual(counted['response']['reservation_deficit'], 1)

    def test_hold_count_version_checks_both_components(self):
        with self.assertRaisesRegex(ValueError, '盘点修订已经变化'):
            apply('hold_fit', dict(HOLD, lens_count_revision=7), RECORDS, POLICY, VIEWER)

    def test_degenerate_or_non_grid_prescription_is_not_silently_coerced(self):
        for bad in (True, -129):
            right = dict(BASE_QUERY['right'], sphere=bad)
            with self.assertRaises(ValueError):
                evaluate(dict(BASE_QUERY, right=right), RECORDS, POLICY, VIEWER)
