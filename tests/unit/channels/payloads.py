"""Cloud API webhook payload builders shared by the channel tests."""
import json

PID = "SIM_PHONE_ID"
GROUP = "120363000000000001@g.us"


def envelope(messages=None, statuses=None, contacts=None, pid=PID):
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550000000", "phone_number_id": pid}}
    if contacts is not None:
        value["contacts"] = contacts
    if messages is not None:
        value["messages"] = messages
    if statuses is not None:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account", "entry": [{"id": "W1", "changes": [{"field": "messages", "value": value}]}]}


RAVI = {"profile": {"name": "Ravi"}, "wa_id": "919800000011", "user_id": "IN.RAVI0001"}
NEHA = {"profile": {"name": "Neha"}, "wa_id": "919800000001", "user_id": "IN.NEHA0001"}


def msg(wamid, mtype="text", body=None, who="919800000011", bsuid="IN.RAVI0001", ts="1796400000", group=GROUP, **extra):
    m = {"from": who, "from_user_id": bsuid, "id": wamid, "timestamp": ts, "type": mtype, **extra}
    if group:
        m["group_id"] = group
    if body is not None:
        m[mtype] = body
    return m


def raw(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
