from app.errors import BusinessError
from app.inventory import change_number, rows_at_head
from tests.support import CatalogCase


class IngestTests(CatalogCase):
    def head(self):
        with self.catalog.store.transaction() as db:
            return rows_at_head(db), change_number(db)

    def test_newer_sequence_updates_and_old_sequence_is_stale(self):
        first = {"id": "demo", "sequence": 5, "record": {"title": "first"}}
        old = dict(first, sequence=4, record={"title": "old"})
        final = dict(first, sequence=6, record={"title": "new"})
        result = self.edit("ingest", {"events": [first, old, final]}, "serial")
        self.assertEqual(result, {"accepted": ["demo", "demo"], "stale": ["demo"], "duplicates": []})
        self.assertEqual(self.head(), ([("demo", 6, {"id": "demo", "title": "new"})], 2))

    def test_semantically_identical_record_is_duplicate(self):
        first = {"id": "demo", "sequence": 1, "record": {"title": "first", "score": 4}}
        repeat = {"id": "demo", "sequence": 1, "record": {"score": 4, "title": "first", "id": "demo"}}
        self.edit("ingest", {"events": [first]}, "one")
        result = self.edit("ingest", {"events": [repeat]}, "two")
        self.assertEqual(result["duplicates"], ["demo"])
        self.assertEqual(self.head()[1], 1)

    def test_conflicting_same_sequence_rolls_entire_batch_back(self):
        one = {"id": "demo", "sequence": 1, "record": {"title": "first"}}
        conflicting = dict(one, record={"title": "different"})
        with self.assertRaisesRegex(BusinessError, "Same sequence"):
            self.edit("ingest", {"events": [one, conflicting]}, "attempt")
        self.assertEqual(self.head(), ([], 0))
        self.assertEqual(self.edit("ingest", {"events": [one]}, "attempt")["accepted"], ["demo"])

    def test_tombstone_hides_record_and_stale_write_does_not_restore(self):
        key = "demo"
        first = {"id": key, "sequence": 1, "record": {"title": "registered"}}
        self.edit("ingest", {"events": [first, {"id": key, "sequence": 2, "withdrawn": True}]}, "withdraw")
        result = self.edit("ingest", {"events": [first]}, "older")
        self.assertEqual(result["stale"], [key])
        self.assertEqual(self.head(), ([], 2))

    def test_rejects_record_id_mismatch_and_bool_sequence(self):
        for raw in (
            {"id": "valid", "sequence": True, "record": {"title": "oops"}},
            {"id": "valid", "sequence": 1, "record": {"id": "other"}},
        ):
            with self.subTest(raw=raw), self.assertRaises(BusinessError):
                self.edit("ingest", {"events": [raw]}, "invalid")
        self.assertEqual(self.head(), ([], 0))
