import math
import sqlite3
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app import review
from app.access import Actor
from app.domain.contracts import POLICY
from app.errors import BusinessError, Conflict, Forbidden
from app.jsoncodec import dump
from tests.support import CatalogCase, PUBLISHER, VIEWER

NEW_POLICY = {**POLICY, "review_marker": "new-rule"}
THIRD_POLICY = {**POLICY, "review_marker": "third-rule"}


def expand(plan):
    return [(question, f"{question}-viewer-{view}", 1, int(view < selectors))
            for question, viewers, selectors in plan for view in range(viewers)]


def scenario(selectors_cold, selectors_hot):
    return expand([(f"cold-{index}", 10, selectors_cold) for index in range(8)]
                  + [(f"hot-{index}", 40, selectors_hot) for index in range(2)])


class ReviewCase(CatalogCase):
    def inject(self, generation, rows):
        impressions, responses = [], []
        for question, actor, views, selected in rows:
            for view in range(views):
                impression = f"imp-{generation}-{question}-{actor}-{view}"
                impressions.append((impression, actor, generation, question, dump(["ITEM-1"])))
                if view < selected:
                    responses.append((impression, "ITEM-1", "selected"))
        with self.catalog.store.transaction(write=True) as db:
            db.executemany("INSERT INTO impressions(id,actor,generation,question,ids) VALUES (?,?,?,?,?)",
                           impressions)
            db.executemany("INSERT INTO responses(impression,item,event) VALUES (?,?,?)", responses)

    def publish(self, policy, expected, key):
        revision = self.edit("stage", {"policy": policy}, f"stage-{key}")["revision"]
        return self.edit("publish", {"revision": revision, "expected_generation": expected},
                         f"publish-{key}")["generation"]

    def review(self, batch, base, candidate, actor=PUBLISHER):
        return self.catalog.review(actor, {"batch": batch, "base_generation": base,
                                           "candidate_generation": candidate})

    def scenario_pair(self):
        base = self.seed()
        self.inject(base, scenario(2, 24))
        candidate = self.publish(NEW_POLICY, base, "candidate")
        self.inject(candidate, scenario(4, 8))
        return base, candidate


class ScenarioReportTests(ReviewCase):
    def test_per_question_and_overall_verdict(self):
        base, candidate = self.scenario_pair()
        report = self.review("weekly-meeting", base, candidate)
        self.assertEqual(report["compared_questions"], 10)
        by_question = {row["question"]: row for row in report["questions"]}
        cold = by_question["cold-0"]
        self.assertEqual((cold["tier"], cold["delta_pp"]), ("cold", 20.0))
        self.assertEqual((cold["base"]["viewers"], cold["base"]["selectors"], cold["base"]["rate"]), (10, 2, 0.2))
        self.assertEqual((cold["candidate"]["viewers"], cold["candidate"]["selectors"]), (10, 4))
        hot = by_question["hot-0"]
        self.assertEqual((hot["tier"], hot["delta_pp"]), ("hot", -40.0))
        self.assertEqual((hot["base"]["rate"], hot["candidate"]["rate"]), (0.6, 0.2))
        weighted = report["exposure_weighted"]
        self.assertEqual((weighted["base"]["rate"], weighted["candidate"]["rate"]), (0.4, 0.3))
        self.assertEqual(weighted["delta_pp"], -10.0)
        equal = report["equal_weighted"]
        self.assertEqual((equal["base_rate"], equal["candidate_rate"], equal["delta_pp"]), (0.28, 0.36, 8.0))
        self.assertEqual(report["tiers"]["hot"]["delta_pp"], -40.0)
        self.assertEqual(report["tiers"]["cold"]["delta_pp"], 20.0)
        self.assertEqual(report["verdict"], "hold")

    def test_repeated_views_never_amplify_either_aggregate(self):
        base = self.seed()
        # alice 重复查看 5 次、选中 3 次，只计 1 次曝光与 1 次选中。
        self.inject(base, [("q", "alice", 5, 3)] + expand([("q", 9, 1)]))
        candidate = self.publish(NEW_POLICY, base, "candidate")
        self.inject(candidate, [("q", "alice", 5, 1)] + expand([("q", 9, 3)]))
        report = self.review("dedup", base, candidate)
        (row,) = report["questions"]
        self.assertEqual((row["base"]["viewers"], row["base"]["views"]), (10, 14))
        self.assertEqual((row["base"]["selectors"], row["base"]["selections"]), (2, 4))
        self.assertEqual(row["base"]["rate"], 0.2)
        self.assertEqual((row["candidate"]["selectors"], row["candidate"]["rate"]), (4, 0.4))
        self.assertEqual(report["exposure_weighted"]["base"]["rate"], 0.2)
        self.assertEqual(report["equal_weighted"]["delta_pp"], 20.0)

    def test_old_records_stay_with_base_and_stored_batch_is_frozen(self):
        base, candidate = self.scenario_pair()
        first = self.review("frozen", base, candidate)
        # 新发布后补录的旧代次选中仍归原代次，但已落库的批次结果不变。
        with self.catalog.store.transaction(write=True) as db:
            db.execute("INSERT INTO responses(impression,item,event) VALUES (?,?,?)",
                       (f"imp-{base}-cold-0-cold-0-viewer-2-0", "ITEM-1", "selected"))
        self.assertEqual(self.review("frozen", base, candidate), first)
        updated = self.review("frozen-recount", base, candidate)
        row = next(row for row in updated["questions"] if row["question"] == "cold-0")
        self.assertEqual(row["base"]["selectors"], 3)
        self.assertEqual(row["candidate"]["selectors"], 4)

    def test_unpaired_questions_are_visible_but_excluded(self):
        base = self.seed()
        self.inject(base, scenario(2, 24) + [("retired", "v1", 6, 3)])
        candidate = self.publish(NEW_POLICY, base, "candidate")
        self.inject(candidate, scenario(4, 8) + [("fresh", "v1", 6, 3)])
        report = self.review("unpaired", base, candidate)
        self.assertEqual(report["compared_questions"], 10)
        self.assertEqual([row["question"] for row in report["unpaired"]["base_only"]], ["retired"])
        self.assertEqual([row["question"] for row in report["unpaired"]["candidate_only"]], ["fresh"])
        self.assertEqual(report["exposure_weighted"]["delta_pp"], -10.0)

    def test_same_and_unknown_generations_are_rejected(self):
        base = self.seed()
        with self.assertRaisesRegex(BusinessError, "distinct"):
            self.review("same", base, base)
        with self.assertRaisesRegex(BusinessError, "does not exist"):
            self.review("missing", base, 99)

    def test_review_requires_audit_permission(self):
        base, candidate = self.scenario_pair()
        with self.assertRaises(Forbidden):
            self.review("denied", base, candidate, actor=VIEWER)


class ReviewIdempotencyTests(ReviewCase):
    def test_retry_returns_one_result_and_one_audit_event(self):
        base, candidate = self.scenario_pair()
        first = self.review("batch-1", base, candidate)
        second = self.review("batch-1", base, candidate)
        self.assertEqual(first, second)
        with self.catalog.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 1)
        events = [event for event in self.catalog.events(PUBLISHER) if event["action"] == "review"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["details"]["batch"], "batch-1")

    def test_same_batch_with_different_content_conflicts(self):
        base, candidate = self.scenario_pair()
        third = self.publish(THIRD_POLICY, candidate, "third")
        self.review("batch-2", base, candidate)
        with self.assertRaises(Conflict):
            self.review("batch-2", base, third)

    def test_concurrent_desks_and_retries_share_single_result(self):
        base, candidate = self.scenario_pair()
        workers = 4
        gate = Barrier(workers)
        desks = ["north-desk", "south-desk"]

        def submit(slot):
            gate.wait(timeout=5)
            actor = Actor(f"{desks[slot % 2]}-{slot // 2}", "publisher")
            return self.review("shared-batch", base, candidate, actor=actor)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(submit, range(workers)))
        self.assertEqual(results, [results[0]] * workers)
        with self.catalog.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reviews WHERE batch='shared-batch'").fetchone()[0], 1)
        events = [event for event in self.catalog.events(PUBLISHER) if event["action"] == "review"]
        self.assertEqual(len(events), 1)

    def test_publish_during_review_never_mixes_generations(self):
        base, candidate = self.scenario_pair()
        staged = self.edit("stage", {"policy": THIRD_POLICY}, "stage-third")["revision"]
        gate = Barrier(2)
        expected = self.review("baseline", base, candidate)

        def submit():
            gate.wait(timeout=5)
            return self.review("racing-batch", base, candidate)

        def publish_third():
            gate.wait(timeout=5)
            generation = self.edit("publish", {"revision": staged, "expected_generation": candidate},
                                   "publish-third")["generation"]
            self.inject(generation, scenario(10, 40))
            return generation

        with ThreadPoolExecutor(max_workers=2) as pool:
            future_review = pool.submit(submit)
            future_publish = pool.submit(publish_third)
            report, third = future_review.result(10), future_publish.result(10)
        self.assertGreater(third, candidate)
        comparable = {key: report[key] for key in ("questions", "exposure_weighted", "equal_weighted", "tiers")}
        baseline = {key: expected[key] for key in comparable}
        self.assertEqual(comparable, baseline)
        self.assertEqual(report["base_generation"], base)
        self.assertEqual(report["candidate_generation"], candidate)


class ReviewPerformanceTests(ReviewCase):
    def test_replay_twenty_thousand_impressions_within_budget(self):
        questions, viewers, copies = 200, 25, 2
        base = self.seed()
        candidate = self.publish(NEW_POLICY, base, "candidate")
        for generation, selectors in ((base, 5), (candidate, 10)):
            rows = [(f'{{"text":"q{index}","store":"north"}}', f"viewer-{index}-{view}", copies,
                     copies if view < selectors else 0)
                    for index in range(questions) for view in range(viewers)]
            self.inject(generation, rows)
        with self.catalog.store.transaction() as db:
            total = db.execute("SELECT COUNT(*) FROM impressions").fetchone()[0]
        self.assertEqual(total, 2 * questions * viewers * copies)

        def replay():
            with self.catalog.store.transaction() as db:
                return review.compare(db, base, candidate)

        runs = 25
        samples = []
        for _ in range(runs):
            started = time.perf_counter()
            report = replay()
            samples.append(time.perf_counter() - started)
        samples.sort()
        p95 = samples[math.ceil(0.95 * runs) - 1]
        self.assertLessEqual(p95, 1.2, f"p95 replay took {p95:.3f}s: {samples}")
        self.assertEqual(report["compared_questions"], questions)
        row = report["questions"][0]
        self.assertEqual((row["base"]["viewers"], row["base"]["views"]), (viewers, viewers * copies))
        self.assertEqual(row["base"]["selectors"], 5)
        self.assertEqual(row["candidate"]["selectors"], 10)

        tracemalloc.start()
        try:
            replay()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLessEqual(peak, 240 * 1024 * 1024, f"peak replay memory {peak} bytes")


class ReviewMigrationTests(CatalogCase):
    def test_v1_database_gains_question_column_and_reviews_table(self):
        legacy = self.database.with_name("v1.sqlite3")
        raw = sqlite3.connect(legacy)
        raw.execute("CREATE TABLE impressions (id TEXT PRIMARY KEY, actor TEXT NOT NULL, "
                    "generation INTEGER NOT NULL, ids TEXT NOT NULL, "
                    "created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        raw.execute("PRAGMA user_version=1")
        raw.commit()
        raw.close()
        from app.db import Store
        store = Store(legacy)
        store.initialize()
        with store.transaction() as db:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(impressions)")}
            self.assertIn("question", columns)
            db.execute("SELECT batch FROM reviews").fetchall()
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
