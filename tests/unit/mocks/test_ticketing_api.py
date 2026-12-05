def ticket(**kw):
    base = {"pod": "pod-allocation", "module": "assignment", "title": "ASN-409 on MH01EW6115", "summary_masked": "Vehicle already mapped",
            "severity": "normal", "dedupe_key": "assignment:MH01EW6115:ASN-409", "entity_refs": ["MH01EW6115"], "error_code": "ASN-409",
            "reporters": ["u***1"], "evidence": [{"kind": "text", "wamid": "wamid.1"}], "source_incident_ids": ["inc_1"]}
    return {**base, **kw}


def test_pods_come_from_modules_yaml(http):
    pods = {p["pod"]: p for p in http.get("/ticketing/pods").json()}
    assert pods["pod-allocation"]["prefix"] == "PA" and "assignment" in pods["pod-allocation"]["modules"]
    assert "pod-triage-humans" in pods and pods["pod-platform"]["prefix"] == "PF"


def test_first_ticket_is_0142_and_ids_count_per_prefix(http):
    a = http.post("/ticketing/tickets", json=ticket(), headers={"Idempotency-Key": "t1"})
    assert a.status_code == 201 and a.json()["deduped"] is False and a.json()["ticket"]["ticket_id"] == "PA-0142"
    b = http.post("/ticketing/tickets", json=ticket(dedupe_key="other"), headers={"Idempotency-Key": "t2"})
    assert b.json()["ticket"]["ticket_id"] == "PA-0143"
    c = http.post("/ticketing/tickets", json=ticket(pod="pod-payments", module="payouts", dedupe_key="p"), headers={"Idempotency-Key": "t3"})
    assert c.json()["ticket"]["ticket_id"] == "PY-0142"


def test_same_dedupe_key_folds_into_the_open_ticket(http):
    http.post("/ticketing/tickets", json=ticket(), headers={"Idempotency-Key": "t1"})
    r = http.post("/ticketing/tickets", json=ticket(reporters=["u***2"], evidence=[{"kind": "image", "wamid": "wamid.2"}],
                                                      source_incident_ids=["inc_2"]), headers={"Idempotency-Key": "t2"})
    assert r.status_code == 200 and r.json()["deduped"] is True
    t = r.json()["ticket"]
    assert t["ticket_id"] == "PA-0142" and t["reporters"] == ["u***1", "u***2"] and t["source_incident_ids"] == ["inc_1", "inc_2"]
    assert len(t["evidence"]) == 2
    assert len(http.get("/ticketing/tickets", params={"pod": "pod-allocation"}).json()) == 1


def test_a_resolved_ticket_does_not_absorb_new_reports(http):
    http.post("/ticketing/tickets", json=ticket(), headers={"Idempotency-Key": "t1"})
    http.patch("/ticketing/tickets/PA-0142", json={"status": "resolved"})
    r = http.post("/ticketing/tickets", json=ticket(), headers={"Idempotency-Key": "t2"})
    assert r.status_code == 201 and r.json()["ticket"]["ticket_id"] == "PA-0143"


def test_idempotent_replay_returns_the_stored_answer(http):
    a = http.post("/ticketing/tickets", json=ticket(), headers={"Idempotency-Key": "same"})
    b = http.post("/ticketing/tickets", json=ticket(), headers={"Idempotency-Key": "same"})
    assert b.status_code == 201 and b.json() == a.json() and b.headers["Idempotent-Replay"] == "true"
    assert len(http.get("/ticketing/tickets").json()) == 1


def test_unknown_pod_is_rejected(http):
    assert http.post("/ticketing/tickets", json=ticket(pod="pod-nope"), headers={"Idempotency-Key": "x"}).status_code == 422


def test_list_filters_get_patch_and_comments(http):
    http.post("/ticketing/tickets", json=ticket(), headers={"Idempotency-Key": "t1"})
    http.post("/ticketing/tickets", json=ticket(pod="pod-platform", module="access_app", dedupe_key="pf"), headers={"Idempotency-Key": "t2"})
    assert [t["ticket_id"] for t in http.get("/ticketing/tickets", params={"pod": "pod-platform"}).json()] == ["PF-0142"]
    assert len(http.get("/ticketing/tickets", params={"dedupe_key": "pf"}).json()) == 1
    assert http.get("/ticketing/tickets", params={"status": "closed"}).json() == []
    assert http.get("/ticketing/tickets/pa-0142").json()["title"].startswith("ASN-409")
    assert http.get("/ticketing/tickets/PA-9999").status_code == 404
    assert http.patch("/ticketing/tickets/PA-0142", json={"status": "in_progress"}).json()["status"] == "in_progress"
    assert http.patch("/ticketing/tickets/PA-0142", json={"status": "bogus"}).status_code == 422
    c = http.post("/ticketing/tickets/PA-0142/comments", json={"author": "gaadidesk", "body_masked": "Another report", "reporter": "u***9",
                                                                 "evidence": [{"kind": "text"}]})
    t = c.json()
    assert t["comments"][0]["body_masked"] == "Another report" and "u***9" in t["reporters"] and len(t["evidence"]) == 2
    assert http.post("/ticketing/tickets/PA-9999/comments", json={"author": "a", "body_masked": "b"}).status_code == 404
