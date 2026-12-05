import json


def key(n="k1"):
    return {"Idempotency-Key": n}


def test_catalogue_route_is_not_swallowed_by_the_reg_route(http):
    rows = http.get("/portal/vehicles/catalogue").json()
    assert len(rows) == 1200 and set(rows[0]) == {"reg_canonical", "reg_display", "state", "rto", "series", "num", "status"}


def test_vehicle_by_any_format_and_404(http):
    for reg in ["MH01EW6115", "mh 01 ew 6115", "MH-01-EW-6115"]:
        assert http.get(f"/portal/vehicles/{reg}").json()["reg_canonical"] == "MH01EW6115"
    r = http.get("/portal/vehicles/KA05MJ9999")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "VEHICLE_NOT_FOUND"


def test_vehicle_search(http):
    assert [v["reg_canonical"] for v in http.get("/portal/vehicles", params={"q": "6115"}).json()] == ["MH01EW6115"]
    assert http.get("/portal/vehicles", params={"q": ""}).json() == []


def test_assignment_shows_driver_status(http):
    row = http.get("/portal/assignments", params={"vehicle": "MH01EW6115"}).json()[0]
    assert (row["dp_id"], row["driver_status"], row["inactive_since"]) == ("DP20931", "inactive", "2026-11-30")
    hist = http.get("/portal/assignments", params={"vehicle": "MH01EW6115", "active": "false"}).json()
    assert all(a["active"] == 0 for a in hist)


def test_driver_search_by_name_and_hub(http):
    rows = http.get("/portal/drivers", params={"name": "Suresh"}).json()
    assert len(rows) >= 3
    assert all(r["hub"] == "Pune" for r in http.get("/portal/drivers", params={"name": "Suresh", "hub": "pune"}).json())
    assert http.get("/portal/drivers/DP20931").json()["status"] == "inactive"
    assert http.get("/portal/drivers/DP00000").status_code == 404


def test_work_orders_onboarding_documents_error_codes(http):
    wo = http.get("/portal/work-orders", params={"vehicle": "MH12QW4471", "status": "open"}).json()
    assert [(w["wo_id"], w["invoice_amount"]) for w in wo] == [("WO-311", 18500)]
    assert http.get("/portal/work_orders", params={"vehicle": "MH12QW4471"}).status_code == 200
    assert http.get("/portal/onboarding/DP10452").json()["otp_attempts_24h"] == 3
    assert http.get("/portal/onboarding/DP00000").status_code == 404
    assert len(http.get("/portal/documents", params={"vehicle": "MH01EW6115"}).json()) == 3
    assert len(http.get("/portal/documents", params={"driver": "DP20931"}).json()) == 2
    assert http.get("/portal/error-codes/asn-409").json()["title"] == "Vehicle already mapped"
    assert len(http.get("/portal/error-codes").json()) == 18
    assert http.get("/portal/error-codes/NOPE-000").status_code == 404


def test_writes_need_an_idempotency_key(http):
    r = http.post("/portal/assignments", json={"vehicle": "MH04GH8812", "dp_id": "DP40218"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    assert http.get("/portal/audit").json() == []


def test_assign_succeeds_once_and_replays_without_a_second_audit_row(http):
    body = {"vehicle": "MH04GH8812", "dp_id": "DP40218"}
    first = http.post("/portal/assignments", json=body, headers=key("a1"))
    again = http.post("/portal/assignments", json=body, headers=key("a1"))
    assert first.status_code == 200 and again.json() == first.json()
    assert again.headers.get("Idempotent-Replay") == "true" and "Idempotent-Replay" not in first.headers
    audit = http.get("/portal/audit").json()
    assert len(audit) == 1 and audit[0]["action"] == "assign" and audit[0]["idempotency_key"] == "a1"
    assert http.get("/portal/assignments", params={"vehicle": "MH04GH8812"}).json()[0]["dp_id"] == "DP40218"


def test_assign_conflicts_use_portal_error_codes(http):
    mapped = http.post("/portal/assignments", json={"vehicle": "MH02AB7781", "dp_id": "DP40218"}, headers=key("c1"))
    assert mapped.status_code == 409 and mapped.json()["detail"]["code"] == "ASN-409" and mapped.json()["detail"]["mapped_to"] == "DP30117"
    maint = http.post("/portal/assignments", json={"vehicle": "MH12QW4471", "dp_id": "DP40218"}, headers=key("c2"))
    assert maint.status_code == 409 and maint.json()["detail"]["code"] == "ASN-423"
    gone = http.post("/portal/assignments", json={"vehicle": "MH04GH8812", "dp_id": "DP20931"}, headers=key("c3"))
    assert gone.status_code == 409 and gone.json()["detail"]["code"] == "ASN-410"
    assert http.post("/portal/assignments", json={"vehicle": "KA05MJ9999", "dp_id": "DP40218"}, headers=key("c4")).status_code == 404
    assert http.get("/portal/audit").json() == []  # failed writes are not audited as changes


def test_a_failed_write_replays_the_same_failure(http):
    body = {"vehicle": "MH02AB7781", "dp_id": "DP40218"}
    a = http.post("/portal/assignments", json=body, headers=key("f1"))
    b = http.post("/portal/assignments", json=body, headers=key("f1"))
    assert a.status_code == b.status_code == 409 and a.json() == b.json()


def test_key_reused_for_a_different_request_is_rejected(http):
    http.post("/portal/assignments", json={"vehicle": "MH04GH8812", "dp_id": "DP40218"}, headers=key("r1"))
    r = http.post("/portal/drivers/DP40218/deactivate", headers=key("r1"))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_approve_work_order(http):
    r = http.post("/portal/work-orders/WO-311/approve", json={"actor": "ops_neha"}, headers=key("w1"))
    assert r.status_code == 200 and r.json()["invoice_amount"] == 18500
    wo = http.get("/portal/work-orders", params={"vehicle": "MH12QW4471"}).json()[0]
    assert (wo["invoice_status"], wo["approved_by"]) == ("approved", "ops_neha")
    again = http.post("/portal/work-orders/WO-311/approve", headers=key("w2"))
    assert again.status_code == 409 and again.json()["detail"]["code"] == "MNT-409"
    assert http.post("/portal/work-orders/WO-999/approve", headers=key("w3")).status_code == 404
    assert [a["actor"] for a in http.get("/portal/audit").json()] == ["ops_neha"]


def test_deactivate_driver_and_vehicle(http):
    assert http.post("/portal/drivers/DP40218/deactivate", headers=key("d1")).status_code == 200
    d = http.get("/portal/drivers/DP40218").json()
    assert d["status"] == "inactive" and d["inactive_since"]
    assert http.post("/portal/drivers/DP40218/deactivate", headers=key("d2")).status_code == 409
    assert http.post("/portal/vehicles/MH02AB7781/deactivate", headers=key("v1")).status_code == 200
    assert http.get("/portal/vehicles/MH02AB7781").json()["status"] == "inactive"
    assert http.get("/portal/assignments", params={"vehicle": "MH02AB7781"}).json() == []
    actions = [json.loads(json.dumps(a))["action"] for a in http.get("/portal/audit").json()]
    assert sorted(actions) == ["deactivate_driver", "deactivate_vehicle"]


def test_chaos_toggle_makes_the_portal_unavailable(http):
    assert http.post("/portal/_chaos", json={"down": True}).json() == {"down": True}
    assert http.get("/portal/vehicles/MH01EW6115").status_code == 503
    assert http.post("/portal/assignments", json={"vehicle": "MH04GH8812", "dp_id": "DP40218"}, headers=key("z")).status_code == 503
    http.post("/portal/_chaos", json={"down": False})
    assert http.get("/portal/vehicles/MH01EW6115").status_code == 200
