from runtime import storage
from runtime.errors import BusinessError
from tests.workshop import BenchCase


class CorrectionTests(BenchCase):
    def build_witnessed_choice(self):
        self.issue()
        self.advance()
        self.sight()
        self.mark()
        self.advance("finished",2,"2026-12-12T09:20:00Z")

    def test_supervisor_correction_appends_and_flips_effective_mark(self):
        self.build_witnessed_choice()
        result=self.correct()
        self.assertEqual((result["correction"]["seq"],result["effective_mark"]),(1,"passed"))
        ledger=self.call("decision-corrections",{"sighting":"SEEN-ONE"})
        self.assertEqual(ledger["original_mark"],"selected")
        self.assertEqual(ledger["effective_mark"],"passed")
        self.assertEqual([row["to_mark"] for row in ledger["corrections"]],["passed"])
        # The original use row is never rewritten.
        with storage.transaction(self.db,write=False) as conn:
            self.assertEqual(conn.execute("SELECT mark FROM uses WHERE sighting='SEEN-ONE'").fetchone()["mark"],
                             "selected")

    def test_correction_requires_admin_role(self):
        self.build_witnessed_choice()
        body={"sighting":"SEEN-ONE","mark":"passed","supervisor":"SUP-LEAD",
              "signed":"2026-12-12T10:00:00Z","received":"2026-12-12T10:05:00Z","reason":"review"}
        for role in ("operator","viewer"):
            with self.subTest(role=role),self.assertRaisesRegex(BusinessError,"Role cannot"):
                self.call("decision-correct",body,role)

    def test_correction_rejects_unknown_and_unwitnessed_sightings(self):
        self.issue()
        self.advance()
        with self.assertRaisesRegex(BusinessError,"Unknown floor exposure"):
            self.correct()
        self.sight()
        with self.assertRaisesRegex(BusinessError,"witnessed selection record"):
            self.correct()

    def test_correction_must_change_the_latest_outcome_and_match_chain(self):
        self.build_witnessed_choice()
        with self.assertRaisesRegex(BusinessError,"must change"):
            self.correct(mark="selected")
        with self.assertRaisesRegex(BusinessError,"does not match"):
            self.correct(from_mark="passed")
        self.correct()
        with self.assertRaisesRegex(BusinessError,"does not match"):
            self.correct(mark="selected",from_mark="selected")
        flipped=self.correct(mark="selected",from_mark="passed")
        self.assertEqual((flipped["correction"]["seq"],flipped["effective_mark"]),(2,"selected"))

    def test_correction_needs_independent_supervisor(self):
        self.build_witnessed_choice()
        with self.assertRaisesRegex(BusinessError,"independent supervisor"):
            self.correct(supervisor="WIT-FLOOR")
        with self.assertRaisesRegex(BusinessError,"independent supervisor"):
            self.correct(supervisor="BOARD-MAIN")

    def test_correction_receipt_windows_and_ordering(self):
        self.build_witnessed_choice()
        with self.assertRaisesRegex(BusinessError,"nonnegative delay window"):
            self.correct(received="2026-12-12T09:06:59Z")
        with self.assertRaisesRegex(BusinessError,"only arrive after the original signature"):
            self.correct(signed="2026-12-12T09:06:30Z",received="2026-12-12T09:06:45Z")
        with self.assertRaisesRegex(BusinessError,"nonnegative delay window"):
            self.correct(signed="2026-12-12T10:00:00Z",received="2026-12-13T10:00:01Z")
        valid=self.correct(signed="2026-12-12T10:00:00Z",received="2026-12-12T10:05:00Z")
        self.assertEqual(valid["effective_mark"],"passed")

    def test_freeze_after_correction_uses_labels_in_force_at_cutoff(self):
        self.build_witnessed_choice()
        before=self.freeze("SAMPLE-BEFORE","2026-12-12T10:00:00Z")
        self.assertEqual(before["frame"]["row_count"],5)
        self.assertEqual(before["positive"],4)
        self.correct()
        after=self.freeze("SAMPLE-AFTER","2026-12-12T10:06:00Z")
        self.assertEqual(after["frame"]["row_count"],5)
        self.assertEqual(after["positive"],3)
        # The earlier frozen frame stays exactly as it was.
        self.assertEqual(self.call("sample-summary",{"frame":"SAMPLE-BEFORE"})["positive"],4)
