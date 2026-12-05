"""FROZEN: planner tool definitions. Claude format (strict) plus a converter for SIE chat_completions."""

from __future__ import annotations

import copy

_ID_STR = {"type": "string"}

PLANNER_TOOLS: list[dict] = [
    {"name": "search_sop", "strict": True,
     "description": "Search the fleet company's Fleet Portal SOPs. Returns top passages with chunk ids and rerank scores. Use for how-to / flow questions.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["query", "module"],
                      "properties": {"query": {"type": "string", "description": "English or Hinglish query, keep IDs verbatim"},
                                     "module": {"type": "string", "description": "module key from modules.yaml or 'any'"}}}},
    {"name": "lookup_vehicle", "strict": True,
     "description": "Read-only Fleet Portal lookup for a vehicle that the matcher already MATCHED. Never call with a guessed number.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["reg_canonical"],
                      "properties": {"reg_canonical": {"type": "string", "pattern": "^[A-Z0-9]{6,12}$"}}}},
    {"name": "lookup_driver", "strict": True,
     "description": "Read-only Fleet Portal lookup for a matched driver partner id.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["dp_id"],
                      "properties": {"dp_id": _ID_STR}}},
    {"name": "get_error_code", "strict": True,
     "description": "Explain a Fleet Portal error code: meaning, typical cause (bug or user error), linked SOP.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["code"],
                      "properties": {"code": _ID_STR}}},
    {"name": "find_open_tickets", "strict": True,
     "description": "List open tickets for a module and entity, to avoid raising duplicates.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["module", "entity"],
                      "properties": {"module": _ID_STR, "entity": _ID_STR}}},
    {"name": "submit_plan", "strict": True,
     "description": "Final step. Submit exactly one plan. Code will validate it against rules and may override it.",
     "input_schema": {
         "type": "object", "additionalProperties": False,
         "required": ["action", "reply_text", "reply_language", "clarifying_slot", "sop_chunk_ids", "ticket_title",
                      "ticket_summary", "severity", "proposed_portal_action", "rationale"],
         "properties": {
             "action": {"type": "string", "enum": ["reply_sop", "raise_ticket", "ask_clarification", "hold_for_approval", "ignore"]},
             "reply_text": {"type": "string", "description": "WhatsApp reply, 2-4 short lines, sender's register"},
             "reply_language": {"type": "string", "enum": ["en", "hi-Latn", "hi-Deva"]},
             "clarifying_slot": {"type": "string", "enum": ["none", "vehicle", "driver", "module", "confirm_entity", "description"]},
             "sop_chunk_ids": {"type": "array", "items": {"type": "string"}},
             "ticket_title": {"type": "string"},
             "ticket_summary": {"type": "string", "description": "Masked; steps, expected vs actual, error code"},
             "severity": {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
             "proposed_portal_action": {
                 "type": "object", "additionalProperties": False, "required": ["type", "target_id", "amount_inr", "reason"],
                 "properties": {
                     "type": {"type": "string", "enum": ["none", "approve_maintenance_invoice", "reimburse_expense", "waive_penalty",
                                                         "adjust_payout", "refund_deposit", "reassign_vehicle", "deactivate_vehicle",
                                                         "deactivate_driver"]},
                     "target_id": {"type": "string"}, "amount_inr": {"type": "number"}, "reason": {"type": "string"}}},
             "rationale": {"type": "string", "description": "One sentence for the trace; cite rule-relevant evidence"}}}},
]

READ_ONLY_TOOLS = {"search_sop", "lookup_vehicle", "lookup_driver", "get_error_code", "find_open_tickets"}


def to_chat_tools(tools: list[dict] | None = None) -> list[dict]:
    """OpenAI-style function tools, as accepted by SIE chat_completions (used by the SIE planner)."""
    out = []
    for t in tools or PLANNER_TOOLS:
        schema = copy.deepcopy(t["input_schema"])
        out.append({"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": schema}})
    return out
