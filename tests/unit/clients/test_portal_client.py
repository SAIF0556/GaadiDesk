import httpx
import pytest

from app.clients.portal import PortalClient, PortalError
from app.contracts.schemas import ErrorCodeRec, VehicleRec


def test_catalogue_and_lookups(portal):
    cat = portal.catalogue()
    assert len(cat) == 1200 and isinstance(cat[0], VehicleRec)
    assert portal.vehicle("mh 01 ew 6115")["reg_canonical"] == "MH01EW6115"
    assert portal.vehicle("KA05MJ9999") is None
    assert [v["reg_canonical"] for v in portal.search_vehicles("6115")] == ["MH01EW6115"]
    assert portal.driver("DP20931")["status"] == "inactive" and portal.driver("DP00000") is None
    assert all(d["hub"] == "Pune" for d in portal.drivers(name="Suresh", hub="Pune"))
    assert portal.assignments(vehicle="MH01EW6115")[0]["dp_id"] == "DP20931"
    assert portal.assignments(vehicle="MH01EW6115", active=False) is not None
    assert portal.work_orders(vehicle="MH12QW4471", status="open")[0]["wo_id"] == "WO-311"
    assert portal.onboarding("DP10452")["otp_attempts_24h"] == 3 and portal.onboarding("DP00000") is None
    assert len(portal.documents(vehicle="MH01EW6115")) == 3 and len(portal.documents(driver="DP20931")) == 2


def test_error_codes_are_typed(portal):
    codes = portal.error_codes()
    assert len(codes) == 18 and all(isinstance(c, ErrorCodeRec) for c in codes)
    assert portal.error_code("ASN-409").sop == "SOP-ASN-02" and portal.error_code("NOPE-1") is None


def test_writes_send_the_idempotency_key_and_are_audited_once(portal):
    out = portal.assign("MH04GH8812", "DP40218", "key-1")
    assert out["ok"] is True
    assert portal.assign("MH04GH8812", "DP40218", "key-1") == out  # replay
    audit = portal.audit()
    assert len(audit) == 1 and audit[0]["idempotency_key"] == "key-1"
    assert portal.approve_work_order("WO-311", "key-2")["wo_id"] == "WO-311"
    assert portal.deactivate_driver("DP40218", "key-3")["action"] == "deactivate_driver"
    assert portal.deactivate_vehicle("MH02AB7781", "key-4")["action"] == "deactivate_vehicle"
    assert len(portal.audit()) == 4


def test_portal_conflicts_raise_with_the_portal_code(portal):
    with pytest.raises(PortalError) as e:
        portal.assign("MH02AB7781", "DP40218", "key-x")
    assert e.value.status == 409 and e.value.code == "ASN-409" and e.value.detail["mapped_to"] == "DP30117"


def test_snapshot_for_the_stale_mapping_case(portal):
    s = portal.snapshot(vehicle="MH01EW6115")
    assert s["available"] is True and s["vehicle"]["status"] == "active"
    assert s["active_assignment"]["dp_id"] == "DP20931" and s["assigned_driver_status"] == "inactive"
    assert s["open_work_orders"] == [] and len(s["vehicle_documents"]) == 3


def test_snapshot_for_maintenance_and_onboarding(portal):
    m = portal.snapshot(vehicle="MH12QW4471")
    assert m["vehicle"]["status"] == "under_maintenance" and [w["wo_id"] for w in m["open_work_orders"]] == ["WO-311"]
    assert m["active_assignment"] is None and m["assigned_driver_status"] is None
    d = portal.snapshot(dp_id="DP10452")
    assert d["driver"]["status"] == "pending" and d["onboarding"]["otp_attempts_24h"] == 3 and len(d["driver_documents"]) == 2
    both = portal.snapshot(vehicle="MH02AB7781", dp_id="DP30117")
    assert both["active_assignment"]["dp_id"] == "DP30117" and both["driver"]["dp_id"] == "DP30117"


def test_snapshot_unknown_entities_and_empty(portal):
    s = portal.snapshot(vehicle="KA05MJ9999")
    assert s["available"] is True and s["vehicle"] is None and s["active_assignment"] is None
    assert portal.snapshot() == {"available": True, "vehicle": None, "driver": None}


def test_snapshot_when_the_portal_is_down_is_not_an_exception():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    c = PortalClient("http://portal.invalid/portal", client=httpx.Client(transport=httpx.MockTransport(boom)))
    assert c.snapshot(vehicle="MH01EW6115", dp_id="DP20931") == {"available": False}


def test_snapshot_when_the_portal_returns_503(portal, mock_app):
    portal._http.post("http://mocks/portal/_chaos", json={"down": True})
    assert portal.snapshot(vehicle="MH01EW6115") == {"available": False}


def test_default_base_url_comes_from_settings():
    assert PortalClient().base_url.endswith("/portal")
