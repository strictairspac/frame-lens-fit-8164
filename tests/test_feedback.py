from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.domain.contracts import POLICY
from app.errors import BusinessError, Conflict, Forbidden
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER, nonempty_example

TEST_POLICY = {**POLICY, "test_feedback_generation": True}


class FeedbackAndRetryTests(CatalogCase):
    def observe(self):
        query, expected = nonempty_example()
        result = self.catalog.search(VIEWER, query, observe=True)
        return {"impression_id": result["impression_id"], "item_id": expected, "event": "selected"}

    def test_duplicate_feedback_is_counted_once(self):
        generation = self.seed()
        payload = self.observe()
        self.assertTrue(self.catalog.add_feedback(VIEWER, payload)["recorded"])
        self.assertFalse(self.catalog.add_feedback(VIEWER, payload)["recorded"])
        measurements = self.catalog.measurements(PUBLISHER, generation)
        self.assertEqual(measurements["generation"], generation)
        self.assertEqual(measurements["impressions"], 1)
        self.assertEqual(measurements["events"], {"selected": 1})

    def test_feedback_rejects_cross_actor_and_nonexposed_item(self):
        self.seed()
        payload = self.observe()
        with self.assertRaises(Forbidden):
            self.catalog.add_feedback(EDITOR, payload)
        with self.assertRaisesRegex(BusinessError, "absent"):
            self.catalog.add_feedback(VIEWER, dict(payload, item_id="absent-test-item"))

    def test_feedback_attribution_survives_new_release(self):
        old = self.seed()
        selected = self.observe()
        staged = self.edit("stage", {"policy": TEST_POLICY}, "stage")
        new = self.edit("publish", {"revision": staged["revision"], "expected_generation": old}, "new")["generation"]
        self.assertGreater(new, old)
        self.assertEqual(self.catalog.add_feedback(VIEWER, selected)["generation"], old)
        measured = self.catalog.measurements(PUBLISHER, new)
        self.assertEqual(measured["events"], {})
        self.assertEqual(measured["previous"]["events"], {"selected": 1})
        self.assertEqual(measured["delta"]["events"]["selected"], -1)

    def test_retry_key_cannot_be_used_for_different_content(self):
        self.edit("stage", {"policy": TEST_POLICY}, "reused")
        with self.assertRaises(Conflict):
            self.edit("stage", {"policy": {}}, "reused")

    def test_concurrent_identical_retries_share_response_and_one_audit_event(self):
        self.seed()
        workers = 4
        gate = Barrier(workers)
        payload = {"policy": TEST_POLICY}

        def concurrent_stage(_):
            gate.wait(timeout=5)
            return self.edit("stage", payload, "shared-key")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(concurrent_stage, range(workers)))
        self.assertEqual(results, [results[0]] * workers)
        self.assertEqual([e["action"] for e in self.catalog.events(PUBLISHER)].count("stage"), 1)

    def test_concurrent_publish_only_one_wins_expected_generation(self):
        before = self.seed()
        one = self.edit("stage", {"policy": TEST_POLICY}, "one")["revision"]
        two = self.edit("stage", {"policy": {**TEST_POLICY, "marker": 2}}, "two")["revision"]
        gate = Barrier(2)

        def publish(revision):
            gate.wait(timeout=5)
            try:
                updated = self.edit("publish", {"revision": revision, "expected_generation": before}, f"pub-{revision}")
                return updated["generation"]
            except Conflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(publish, [one, two]))
        self.assertEqual(result.count("conflict"), 1)
        self.assertEqual(self.catalog.status()["generation"], before + 1)
