from app.domain.contracts import COMMANDS, DEMOS, POLICY, RECORDS
from app.access import Actor
from app.errors import BusinessError, Conflict, Forbidden
from tests.support import CatalogCase, EDITOR, PREVIEWER, VIEWER, nonempty_example


class PolicyTests(CatalogCase):
    def test_preview_can_be_compared_with_measured_live_state(self):
        generation = self.seed()
        query, _ = nonempty_example()
        reference = self.catalog.search(PREVIEWER, query)["items"]
        top = reference[0]["id"] if reference else None
        preview = self.catalog.preview(PREVIEWER, {"examples": [[query, top], [query, "intentionally-wrong"]]})
        self.assertEqual(preview["total"], 2)
        self.assertEqual(preview["matched"], 1)
        actual = self.catalog.search(VIEWER, query)
        self.assertEqual(preview["checksum"], actual["snapshot"])
        self.assertEqual(actual["generation"], generation)

    def test_editor_can_stage_but_cannot_publish(self):
        generation = self.seed()
        staged = self.edit("stage", {"policy": dict(POLICY, test_revision=True)}, "stage", EDITOR)
        self.assertGreater(staged["revision"], 1)
        with self.assertRaises(Forbidden):
            self.edit("publish", {"revision": staged["revision"], "expected_generation": generation}, "permission", EDITOR)
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_invalid_preview_examples_rejected(self):
        self.seed()
        for examples in ([], [[{"text": "arbitrary"}, object()]], [[DEMOS[0][0]]]):
            with self.subTest(examples=examples), self.assertRaises(BusinessError):
                self.catalog.preview(EDITOR, {"examples": examples})

    def test_draft_change_after_preview_blocks_cas_publish(self):
        generation = self.seed()
        preview = self.catalog.preview(EDITOR, {})
        record = RECORDS[0]
        self.edit("ingest", {"events": [{"id": record["id"], "sequence": 2, "record": record}]}, "new-input")
        with self.assertRaisesRegex(Conflict, "Draft changed"):
            self.edit("publish", {"revision": preview["revision"], "expected_generation": generation,
                                  "expected_high_water": preview["high_water"]}, "stale-preview")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_policy_content_deduplicates_replays(self):
        generation = self.seed()
        policy = dict(POLICY, test_revision="candidate")
        first = self.edit("stage", {"policy": policy}, "first")
        reversed_keys = dict(reversed(list(policy.items())))
        self.assertEqual(first, self.edit("stage", {"policy": reversed_keys}, "second"))
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_preview_checksum_binds_example_set_and_publishes_matching_case(self):
        generation = self.seed()
        actor = Actor(PREVIEWER.name, "publisher")
        query, _ = nonempty_example()
        ranked = self.catalog.search(actor, query)["items"]
        top = ranked[0]["id"] if ranked else None
        staged = self.edit("stage", {"policy": {**POLICY, "test_preview_checksum": True}}, "stage")
        examples = [[query, top]]
        preview = self.catalog.preview(actor, {"revision": staged["revision"], "examples": examples})
        payload = {"revision": staged["revision"], "expected_generation": generation,
                   "expected_high_water": preview["high_water"], "expected_checksum": preview["checksum"],
                   "expected_preview_checksum": preview["preview_checksum"], "require_match": True}
        with self.assertRaisesRegex(Conflict, "Draft changed"):
            self.edit("publish", {**payload, "examples": [[query, "intentionally-wrong"]]}, "changed-example", actor)
        with self.assertRaisesRegex(Conflict, "Draft changed"):
            self.edit("publish", {**payload, "expected_checksum": "0" * 64, "examples": examples},
                      "wrong-document-digest", actor)
        result = self.edit("publish", {**payload, "examples": examples}, "matching-example", actor)
        self.assertGreater(result["generation"], generation)

    def test_strict_example_checked_before_release(self):
        generation = self.seed()
        query, _ = nonempty_example()
        body = {"revision": 1, "expected_generation": generation, "require_match": True,
                "examples": [[query, "intentionally-wrong"]]}
        with self.assertRaisesRegex(Conflict, "failed requested release checks"):
            self.edit("publish", body, "failed-fixture")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_workflow_cannot_accidentally_promote_a_pending_draft(self):
        generation = self.seed()
        record = RECORDS[0]
        self.edit("ingest", {"events": [{"id": record["id"], "sequence": 2, "record": record}]}, "draft")
        payload = {"command": next(iter(COMMANDS)), "expected_generation": generation, "payload": {}}
        with self.assertRaisesRegex(Conflict, "draft differs"):
            self.edit("operate", payload, "draft-conflict")
        self.assertEqual(self.catalog.status()["generation"], generation)
