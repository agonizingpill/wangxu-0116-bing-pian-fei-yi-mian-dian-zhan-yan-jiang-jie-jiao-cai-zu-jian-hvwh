"""Publish versioned backtests over frozen samples with correction-watermark control.

A publication stores the frozen frame, the split, every scored prediction and its
squared error, and the correction sequence (watermark) that was in force. Rows are
append-only: a failed publication rolls back entirely and keeps every older version,
and an old code plus version still resolves the backtest as it was first released.
"""
from domain import parse, samples
from runtime.errors import BusinessError


def run(conn,code,version=None):
    if version is None:
        row=conn.execute("SELECT max(version) AS version FROM backtest_runs WHERE code=?",(code,)).fetchone()
        version=row["version"] if row["version"] is not None else 0
        if version==0:
            raise BusinessError("Unknown backtest publication",404)
    return parse.lookup(conn.execute(
        "SELECT * FROM backtest_runs WHERE code=? AND version=?",(code,version)),"backtest publication")


def publish(conn,body,_role):
    code=parse.code(body["code"],"backtest code")
    report=samples.holdout_report(conn,body["frame"],body["split"])
    if "expected_correction_seq" in body and body["expected_correction_seq"] is not None:
        expected=parse.integer(body["expected_correction_seq"],"expected correction watermark",0,10**9)
        if expected!=report["correction_seq"]:
            raise BusinessError("Correction watermark moved before publication; recompute the backtest",409)
    latest=conn.execute("SELECT max(version) AS version FROM backtest_runs WHERE code=?",(code,)).fetchone()
    version=(latest["version"] or 0)+1
    conn.execute(
        "INSERT INTO backtest_runs(code,version,frame,split_at,prior,brier,training_rows,"
        "test_rows,crossing_rows,correction_seq) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (code,version,report["frame"],report["split"],report["prior"],report["brier"],
         report["training_rows"],report["test_rows"],report["crossing_rows"],report["correction_seq"]),
    )
    conn.executemany(
        "INSERT INTO backtest_predictions(run_code,run_version,position,sighting,excerpt,shown,"
        "label,prediction,squared_error) VALUES(?,?,?,?,?,?,?,?,?)",
        [(code,version,position,item["sighting"],item["excerpt"],item["shown"],item["label"],
          item["prediction"],round((item["prediction"]-item["label"])**2,7))
         for position,item in enumerate(report["scored"],1)],
    )
    return fetch(conn,{"code":code,"version":version},"admin")


def fetch(conn,body,_role):
    version=body.get("version")
    if version is not None:
        parse.integer(version,"backtest version",1,10**6)
    record=run(conn,parse.code(body["code"],"backtest code"),version)
    rows=conn.execute(
        "SELECT sighting,excerpt,shown,label,prediction,squared_error FROM backtest_predictions "
        "WHERE run_code=? AND run_version=? ORDER BY position",(record["code"],record["version"]),
    ).fetchall()
    latest=conn.execute("SELECT max(version) AS version FROM backtest_runs WHERE code=?",
                        (record["code"],)).fetchone()["version"]
    return {"code":record["code"],"version":record["version"],"latest_version":latest,
            "frame":record["frame"],"split":record["split_at"],"prior":record["prior"],
            "brier":record["brier"],"training_rows":record["training_rows"],
            "test_rows":record["test_rows"],"crossing_rows":record["crossing_rows"],
            "correction_seq":record["correction_seq"],"published_at":record["published_at"],
            "predictions":rows}


def versions(conn,body,_role):
    code=parse.code(body["code"],"backtest code")
    rows=conn.execute(
        "SELECT code,version,frame,split_at,brier,test_rows,correction_seq,published_at "
        "FROM backtest_runs WHERE code=? ORDER BY version",(code,),
    ).fetchall()
    if not rows:
        raise BusinessError("Unknown backtest publication",404)
    return {"code":code,"versions":rows}


def stale(conn,body,_role):
    frame=body.get("frame")
    if frame is not None:
        frame=parse.code(frame,"frozen sample frame")
    # Only the latest version of each published code can be sent back for recompute;
    # superseded versions remain fetchable but never block the stale queue.
    query=(
        "WITH latest AS (SELECT code,max(version) AS version FROM backtest_runs GROUP BY code) "
        "SELECT r.code,r.version,r.frame,r.split_at,r.correction_seq,"
        "  (SELECT max(seq) FROM decision_corrections) AS current_seq,"
        "  (SELECT count(*) FROM decision_corrections d JOIN evidence_rows e ON e.sighting=d.sighting "
        "   WHERE e.frame=r.frame AND d.seq>r.correction_seq) AS missed_corrections "
        "FROM backtest_runs r JOIN latest l ON l.code=r.code AND l.version=r.version WHERE "
        "EXISTS(SELECT 1 FROM decision_corrections d JOIN evidence_rows e ON e.sighting=d.sighting "
        "       WHERE e.frame=r.frame AND d.seq>r.correction_seq)")
    args=[]
    if frame is not None:
        query+=" AND r.frame=?"
        args.append(frame)
    query+=" ORDER BY r.code,r.version"
    rows=conn.execute(query,args).fetchall()
    return {"stale":rows,"count":len(rows),
            "current_correction_seq":conn.execute("SELECT max(seq) AS seq FROM decision_corrections").fetchone()["seq"] or 0}
