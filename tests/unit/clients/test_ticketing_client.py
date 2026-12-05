import pytest

from app.clients.ticketing import TicketingClient, TicketingError
from app.contracts.schemas import Ticket


def mk(**kw) -> Ticket:
    base = {
        "pod": "pod-allocation", "module": "assignment", "title": "ASN-409 on MH01EW6115", "summary_masked": "Vehicle already mapped",
        "dedupe_key": "assignment:MH01EW6115:ASN-409", "entity_refs": ["MH01EW6115"], "error_code": "ASN-409", "reporters": ["u***1"],
        "evidence": [{"kind": "text", "wamid": "wamid.1"}], "source_incident_ids": ["inc_1"],
    }
    return Ticket(**{**base, **kw})


def test_create_then_dedupe(ticketing):
    t1, d1 = ticketing.create(mk(), "k1")
    assert t1.ticket_id == "PA-0142" and d1 is False and t1.status == "open"
    t2, d2 = ticketing.create(mk(reporters=["u***2"], source_incident_ids=["inc_2"]), "k2")
    assert d2 is True and t2.ticket_id == "PA-0142" and t2.reporters == ["u***1", "u***2"] and t2.source_incident_ids == ["inc_1", "inc_2"]
    t3, d3 = ticketing.create(mk(), "k1")  # same idempotency key: stored answer
    assert (t3.ticket_id, d3) == ("PA-0142", False)


def test_list_comment_patch_pods(ticketing):
    ticketing.create(mk(), "k1")
    ticketing.create(mk(pod="pod-platform", module="access_app", dedupe_key="pf"), "k2")
    assert [t.ticket_id for t in ticketing.list(pod="pod-platform")] == ["PF-0142"]
    assert len(ticketing.list(dedupe_key="assignment:MH01EW6115:ASN-409", status="open")) == 1
    t = ticketing.comment("PA-0142", "gaadidesk", "second report", evidence=[{"kind": "image"}], reporter="u***7")
    assert "u***7" in t.reporters and len(t.evidence) == 2
    assert ticketing.patch("PA-0142", "resolved").status == "resolved"
    assert ticketing.list(status="open")[0].ticket_id == "PF-0142"
    pods = {p["pod"]: p for p in ticketing.pods()}
    assert pods["pod-allocation"]["prefix"] == "PA" and pods["pod-platform"]["open_tickets"] == 1


def test_errors_surface(ticketing):
    with pytest.raises(TicketingError) as e:
        ticketing.create(mk(pod="pod-nope"), "k9")
    assert e.value.status == 422
    with pytest.raises(TicketingError):
        ticketing.patch("PA-9999", "closed")


def test_default_base_url_comes_from_settings():
    assert TicketingClient().base_url.endswith("/ticketing")
