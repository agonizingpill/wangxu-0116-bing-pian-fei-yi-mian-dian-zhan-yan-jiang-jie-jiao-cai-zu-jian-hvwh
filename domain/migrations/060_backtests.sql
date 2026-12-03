CREATE TABLE backtest_runs (
    code TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version>0),
    frame TEXT NOT NULL REFERENCES frozen_sets(code),
    split_at TEXT NOT NULL,
    prior REAL NOT NULL,
    brier REAL,
    training_rows INTEGER NOT NULL CHECK(training_rows>=0),
    test_rows INTEGER NOT NULL CHECK(test_rows>=0),
    crossing_rows INTEGER NOT NULL CHECK(crossing_rows>=0),
    correction_seq INTEGER NOT NULL CHECK(correction_seq>=0),
    published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(code,version)
);
CREATE TABLE backtest_predictions (
    run_code TEXT NOT NULL,
    run_version INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK(position>0),
    sighting TEXT NOT NULL,
    excerpt TEXT NOT NULL,
    shown TEXT NOT NULL,
    label INTEGER NOT NULL CHECK(label IN(0,1)),
    prediction REAL NOT NULL,
    squared_error REAL NOT NULL CHECK(squared_error>=0),
    PRIMARY KEY(run_code,run_version,position),
    FOREIGN KEY(run_code,run_version) REFERENCES backtest_runs(code,version)
);
CREATE INDEX backtest_frame_lookup ON backtest_runs(frame);
