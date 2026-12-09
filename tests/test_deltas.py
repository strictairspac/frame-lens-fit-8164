import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.access import Actor
from app.domain.contracts import RECORDS
from app.errors import BusinessError, Conflict, Forbidden
from app.service import CatalogService


class DeltaTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = CatalogService(Path(folder.name) / "catalog.db")
        self.staff = Actor("release-desk", "publisher")
        self.release = self.service.seed()
        self.seed_ceiling = self.release["high_water"]

    def draft(self, key="delta-fixture", sequence=1, withdrawn=False):
        event = {"id": key, "sequence": sequence, "withdrawn": withdrawn,
                 "record": {"id": key, "title": "输入游标复核件"}}
        return self.service.edit(self.staff, "ingest", {"events": [event]}, f"{key}-{sequence}")

    def test_page_bounds_do_not_move_with_new_writes(self):
        first = self.service.deltas(self.staff, limit=1)
        self.draft()
        remaining = self.service.deltas(self.staff, first["after"], first["ceiling"], 100)
        self.assertEqual(remaining["after"], first["ceiling"])
        self.assertNotIn("delta-fixture", {record["id"] for record in remaining["changes"]})

    def test_page_exposes_sequences_and_tombstones(self):
        self.draft()
        self.draft(sequence=2, withdrawn=True)
        page = self.service.deltas(self.staff, self.seed_ceiling)
        self.assertEqual([(row["sequence"], row["withdrawn"]) for row in page["changes"]],
                         [(1, False), (2, True)])
        self.assertTrue(all("record" not in row for row in page["changes"]))

    def test_draft_ahead_is_reset_after_publish(self):
        key = RECORDS[0]["id"]
        current = self.service.deltas(self.staff, self.seed_ceiling)
        self.assertFalse(current["changes"])
        self.service.edit(self.staff, "ingest", {"events": [{"id": key, "sequence": 2,
                          "record": RECORDS[0]}]}, "retake-ingest")
        page = self.service.deltas(self.staff, self.seed_ceiling)
        self.assertTrue(page["changes"][0]["after_publication"])
        published = self.service.edit(self.staff, "publish", {"expected_generation": self.release["generation"],
                                      "revision": self.release["revision"]}, "retake-publish")
        again = self.service.deltas(self.staff, self.seed_ceiling, page["ceiling"])
        self.assertFalse(again["changes"][0]["after_publication"])
        self.assertEqual(again["published_generation"], published["generation"])

    def test_bad_cursor_and_limit_fail_structurally(self):
        with self.assertRaises(Conflict):
            self.service.deltas(self.staff, after=self.seed_ceiling + 1)
        with self.assertRaises(BusinessError):
            self.service.deltas(self.staff, limit=101)

    def test_viewer_cannot_read_draft_metadata(self):
        with self.assertRaises(Forbidden):
            self.service.deltas(Actor("reader", "viewer"))

    def test_rollback_requires_explicit_existing_target(self):
        with self.assertRaises(BusinessError):
            self.service.edit(self.staff, "rollback", {"expected_generation": self.release["generation"]}, "bad")
