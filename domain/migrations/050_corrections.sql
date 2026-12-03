CREATE TABLE decision_corrections (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    sighting TEXT NOT NULL REFERENCES sightings(id),
    from_mark TEXT NOT NULL CHECK(from_mark IN('selected','passed')),
    to_mark TEXT NOT NULL CHECK(to_mark IN('selected','passed')),
    supervisor TEXT NOT NULL,
    signed_at TEXT NOT NULL,
    received TEXT NOT NULL,
    reason TEXT NOT NULL,
    CHECK(to_mark<>from_mark)
);
CREATE INDEX decision_correction_sightings ON decision_corrections(sighting);
