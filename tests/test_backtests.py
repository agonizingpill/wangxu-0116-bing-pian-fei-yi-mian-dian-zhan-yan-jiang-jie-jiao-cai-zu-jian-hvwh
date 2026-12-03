from runtime import storage
from runtime.errors import BusinessError
from tests.workshop import BenchCase


class BacktestTests(BenchCase):
    def build_frozen_frame(self):
        # Mirrors the holdout fixture: 4 seed rows + 2 fresh witnessed rows.
        self.issue()
        self.advance()
        self.sight()
        self.mark(received="2026-12-12T09:10:00Z")
        self.sight("LIVE-B",excerpt="PART-TABLE",seen="2026-12-12T09:12:00Z",
                   received="2026-12-12T09:12:50Z")
        self.mark("LIVE-B",selected="2026-12-12T09:13:00Z",received="2026-12-12T09:14:00Z")
        self.advance("finished",2,"2026-12-12T09:20:00Z")
        return self.freeze("SAMPLE-ALL","2026-12-12T09:25:00Z")

    def test_publication_contains_sample_predictions_and_errors_together(self):
        self.build_frozen_frame()
        report=self.call("sample-holdout",{"frame":"SAMPLE-ALL","split":"2026-12-12T09:09:00Z"})
        published=self.publish()
        self.assertEqual((published["version"],published["latest_version"],published["correction_seq"]),
                         (1,1,0))
        self.assertEqual(len(published["predictions"]),report["test_rows"])
        for row in published["predictions"]:
            self.assertAlmostEqual(row["squared_error"],(row["prediction"]-row["label"])**2,places=6)
            self.assertIn("sighting",row.keys())
        self.assertEqual(published["brier"],report["brier"])

    def test_training_ignores_post_split_signatures_but_evaluation_uses_latest(self):
        self.build_frozen_frame()
        first=self.publish()
        self.assertEqual(first["predictions"][0]["sighting"],"SEEN-LIVE-B")
        self.assertEqual(first["predictions"][0]["label"],1)
        # A correction arriving after the split flips only evaluation labels; training
        # rows keep trusting signatures already received before the split.
        self.correct(sighting="SEEN-LIVE-B",received="2026-12-12T10:05:00Z")
        rerun=self.call("sample-holdout",{"frame":"SAMPLE-ALL","split":"2026-12-12T09:09:00Z"})
        self.assertEqual(rerun["scored"][0]["label"],0)
        second=self.publish()
        self.assertEqual((second["version"],second["correction_seq"]),(2,1))
        self.assertEqual(second["predictions"][0]["label"],0)
        self.assertNotEqual(second["brier"],first["brier"])
        # Training size and prior are untouched by the post-split correction.
        self.assertEqual((second["training_rows"],second["prior"]),(first["training_rows"],first["prior"]))

    def test_pre_split_correction_reaches_training_labels(self):
        self.build_frozen_frame()
        self.correct(sighting="SEEN-B",mark="passed",from_mark="selected",
                     signed="2026-12-12T09:08:30Z",received="2026-12-12T09:08:45Z")
        report=self.publish()
        self.assertEqual(report["correction_seq"],1)
        # SEEN-B was a seed positive; correcting it to passed before the split lowers the prior.
        baseline=self.call("sample-holdout",{"frame":"SAMPLE-ALL","split":"2026-12-12T09:09:00Z"})
        slim=[{"sighting":r["sighting"],"excerpt":r["excerpt"],"label":r["label"],
               "prediction":r["prediction"],"shown":r["shown"]} for r in report["predictions"]]
        self.assertEqual(slim,baseline["scored"])
        self.assertEqual(report["prior"],(2+1)/(4+2))
        self.assertLess(report["prior"],(3+1)/(4+2))

    def test_old_code_and_version_still_resolve_the_original_publication(self):
        self.build_frozen_frame()
        first=self.publish()
        self.correct(received="2026-12-12T10:05:00Z")
        self.publish()
        old=self.call("backtest-fetch",{"code":"BACK-MAIN","version":1},"viewer")
        self.assertEqual(old["predictions"],first["predictions"])
        self.assertEqual((old["version"],old["latest_version"]),(1,2))
        listing=self.call("backtest-versions",{"code":"BACK-MAIN"},"viewer")
        self.assertEqual([row["version"] for row in listing["versions"]],[1,2])
        with self.assertRaisesRegex(BusinessError,"backtest publication"):
            self.call("backtest-fetch",{"code":"BACK-MAIN","version":3})

    def test_stale_runs_are_flagged_until_recomputed(self):
        self.build_frozen_frame()
        self.publish()
        self.correct(sighting="SEEN-LIVE-B",received="2026-12-12T10:05:00Z")
        stale=self.call("backtest-stale",{})
        self.assertEqual(stale["count"],1)
        self.assertEqual(stale["stale"][0]["missed_corrections"],1)
        self.assertEqual((stale["stale"][0]["version"],stale["stale"][0]["current_seq"]),(1,1))
        self.publish()
        self.assertEqual(self.call("backtest-stale",{})["count"],0)

    def test_publish_concurrency_guard_rejects_stale_watermark(self):
        self.build_frozen_frame()
        self.correct(sighting="SEEN-LIVE-B",received="2026-12-12T10:05:00Z")
        with self.assertRaisesRegex(BusinessError,"Correction watermark moved"):
            self.publish(expected_correction_seq=0)
        published=self.publish(expected_correction_seq=1)
        self.assertEqual(published["correction_seq"],1)

    def test_failed_publication_keeps_the_previous_version_complete(self):
        self.build_frozen_frame()
        first=self.publish()
        before=set()
        with storage.transaction(self.db,write=False) as conn:
            before={row[0] for row in conn.execute("SELECT code FROM backtest_runs")}
            self.assertEqual(conn.execute("SELECT count(*) FROM backtest_predictions").fetchone()[0],
                             first["test_rows"])
        with self.assertRaises(BusinessError):
            self.publish(split="2026-12-12T09:25:00Z")
        with storage.transaction(self.db,write=False) as conn:
            self.assertEqual({row[0] for row in conn.execute("SELECT code FROM backtest_runs")},before)
            self.assertEqual(conn.execute("SELECT count(*) FROM backtest_predictions").fetchone()[0],
                             first["test_rows"])
        refetched=self.call("backtest-fetch",{"code":"BACK-MAIN"})
        self.assertEqual((refetched["version"],refetched["predictions"]),(1,first["predictions"]))

    def test_frozen_evidence_rows_are_never_rewritten_by_corrections(self):
        self.build_frozen_frame()
        original=self.call("sample-page",{"frame":"SAMPLE-ALL","limit":100})
        self.correct(sighting="SEEN-LIVE-B",received="2026-12-12T10:05:00Z")
        self.publish()
        self.assertEqual(self.call("sample-page",{"frame":"SAMPLE-ALL","limit":100}),original)

    def test_publish_requires_admin_but_reads_allow_all_roles(self):
        self.build_frozen_frame()
        with self.assertRaisesRegex(BusinessError,"Role cannot"):
            self.call("backtest-publish",
                      {"code":"BACK-MAIN","frame":"SAMPLE-ALL","split":"2026-12-12T09:09:00Z"},
                      "operator")
        self.publish()
        self.assertEqual(self.call("backtest-fetch",{"code":"BACK-MAIN"},"viewer")["code"],"BACK-MAIN")
        with self.assertRaisesRegex(BusinessError,"Role cannot"):
            self.call("backtest-stale",{},"viewer")
