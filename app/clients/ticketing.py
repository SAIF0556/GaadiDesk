"""Ticketing client: create (de-duplicated by dedupe_key), list, comment, patch."""

from __future__ import annotations

import httpx

from app.contracts.schemas import Ticket

TIMEOUT = 5.0


class TicketingError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"ticketing {status} {message}")
        self.status, self.message = status, message


def _raise(resp: httpx.Response) -> None:
    if not resp.is_success:
        raise TicketingError(resp.status_code, resp.text[:200])


class TicketingClient:
    def __init__(self, base_url: str | None = None, client: httpx.Client | None = None):
        if base_url is None:
            from app.settings import get_settings

            base_url = get_settings().ticketing_base_url
        self.base_url = base_url.rstrip("/")
        self._http = client or httpx.Client(timeout=TIMEOUT)  # an injected client (tests) keeps its own timeouts

    @staticmethod
    def _ticket(raw: dict) -> Ticket:
        return Ticket(**{k: v for k, v in raw.items() if k in Ticket.model_fields})

    def create(self, ticket: Ticket, idempotency_key: str) -> tuple[Ticket, bool]:
        """Returns (ticket, deduped). deduped=True means an open ticket with the same dedupe_key absorbed this report."""
        r = self._http.post(f"{self.base_url}/tickets", json=ticket.model_dump(mode="json"), headers={"Idempotency-Key": idempotency_key})
        _raise(r)
        body = r.json()
        return self._ticket(body["ticket"]), bool(body["deduped"])

    def list(self, pod: str | None = None, status: str | None = None, dedupe_key: str | None = None) -> list[Ticket]:
        params = {k: v for k, v in {"pod": pod, "status": status, "dedupe_key": dedupe_key}.items() if v}
        r = self._http.get(f"{self.base_url}/tickets", params=params)
        _raise(r)
        return [self._ticket(t) for t in r.json()]

    def comment(self, ticket_id: str, author: str, body_masked: str, evidence: list[dict] | None = None, reporter: str | None = None) -> Ticket:
        r = self._http.post(f"{self.base_url}/tickets/{ticket_id}/comments",
                            json={"author": author, "body_masked": body_masked, "evidence": evidence or [], "reporter": reporter})
        _raise(r)
        return self._ticket(r.json())

    def patch(self, ticket_id: str, status: str) -> Ticket:
        r = self._http.patch(f"{self.base_url}/tickets/{ticket_id}", json={"status": status})
        _raise(r)
        return self._ticket(r.json())

    def pods(self) -> list[dict]:
        r = self._http.get(f"{self.base_url}/pods")
        _raise(r)
        return r.json()
