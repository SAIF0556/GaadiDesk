"""Planner facade: Claude (strict tools) or SIE-served Qwen3.8 (tool calling), then a rules-only fallback.

The planner chooses among allowed actions and drafts text. Code validates the plan against the rules afterwards,
so a weak or missing plan can never act on its own. Returns (Plan | None, provider_used, degraded_flags)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any
from collections.abc import Callable

from pydantic import ValidationError

from app.agent.prompts import SYSTEM_PROMPT, render_evidence
from app.contracts.schemas import Evidence, Plan
from app.contracts.tools import PLANNER_TOOLS, to_chat_tools
from app.settings import get_settings

log = logging.getLogger("gaadidesk.planner")
SIE_PLANNER_MODEL = "Qwen/Qwen3.8-27B-FP8"
MAX_TOOL_CALLS = 4
WALL_CLOCK_S = 90.0


class PlannerRefused(RuntimeError):
    pass


class PlannerNoPlan(RuntimeError):
    pass


ToolImpl = dict[str, Callable[..., Any]]


def _coerce_plan(raw: dict) -> Plan:
    raw = dict(raw)
    pa = raw.get("proposed_portal_action")
    if isinstance(pa, str):  # some models stringify nested objects
        try:
            raw["proposed_portal_action"] = json.loads(pa)
        except json.JSONDecodeError:
            raw["proposed_portal_action"] = {}
    return Plan.model_validate(raw)


def plan_with_sie(sie, ev: Evidence, tools: ToolImpl, *, trace_id: str, rule_hint: str | None = None) -> Plan:
    """Qwen3.8 on SIE with OpenAI-style tool calling. Read-only tools, then submit_plan."""
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": render_evidence(ev, rule_hint)}]
    chat_tools = to_chat_tools()
    started, used, nudged = time.time(), 0, False
    for _ in range(MAX_TOOL_CALLS + 3):
        if time.time() - started > WALL_CLOCK_S:
            break
        reply = sie.chat(SIE_PLANNER_MODEL, messages, step="llm.plan", trace_id=trace_id, tools=chat_tools,
                         max_completion_tokens=1500, temperature=0.1)
        msg = ((reply or {}).get("choices") or [{}])[0].get("message", {})
        calls = msg.get("tool_calls") or []
        if not calls:
            if nudged:
                break
            nudged = True
            messages.append({"role": "assistant", "content": msg.get("content") or ""})
            messages.append({"role": "user", "content": "Call submit_plan now with your final plan."})
            continue
        messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
        for call in calls:
            fn = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            if fn == "submit_plan":
                try:
                    return _coerce_plan(args)
                except ValidationError as exc:
                    messages.append({"role": "tool", "tool_call_id": call["id"],
                                     "content": json.dumps({"error": "invalid plan", "detail": str(exc)[:300]})})
                    continue
            used += 1
            if fn not in tools or used > MAX_TOOL_CALLS:
                out: Any = {"error": "tool unavailable or budget used; call submit_plan now"}
            else:
                try:
                    out = tools[fn](**args)
                except Exception as exc:  # tool errors go back to the model, not up
                    out = {"error": str(exc)[:200]}
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(out, ensure_ascii=False, default=str)})
    raise PlannerNoPlan("no valid submit_plan from the SIE planner")


def plan_with_claude(ev: Evidence, tools: ToolImpl, *, rule_hint: str | None = None) -> Plan:
    """Claude via the Anthropic SDK. NOT exercised in this build (no Anthropic key was available);
    written to the spec: auto tool choice, strict tools, effort via output_config, refusal check."""
    import anthropic

    s = get_settings()
    client = anthropic.Anthropic(api_key=s.anthropic_api_key or None)
    messages: list[dict] = [{"role": "user", "content": render_evidence(ev, rule_hint)}]
    for _ in range(MAX_TOOL_CALLS + 1):
        resp = client.messages.create(model=s.planner_model, max_tokens=2048, system=SYSTEM_PROMPT, tools=PLANNER_TOOLS,
                                      tool_choice={"type": "auto"}, messages=messages,
                                      extra_body={"output_config": {"effort": s.planner_effort}})
        if resp.stop_reason == "refusal":
            raise PlannerRefused("claude refused")
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            if block.name == "submit_plan":
                return _coerce_plan(block.input)
            try:
                out = tools[block.name](**block.input)
            except Exception as exc:
                out = {"error": str(exc)[:200]}
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(out, ensure_ascii=False, default=str)})
        messages.append({"role": "user", "content": results or "Call submit_plan now with your final plan."})
    raise PlannerNoPlan("tool budget exhausted")


def make_plan(sie, ev: Evidence, tools: ToolImpl, *, trace_id: str, rule_hint: str | None = None) -> tuple[Plan | None, str, list[str]]:
    """Try the configured provider, then the SIE planner, then give up (rules act alone)."""
    s = get_settings()
    degraded: list[str] = []
    order = ["anthropic", "sie"] if s.planner_provider == "anthropic" and s.anthropic_api_key else ["sie"]
    if getattr(sie, "is_fake", False):
        order = []  # offline tests inject their own planner
    for provider in order:
        try:
            if provider == "anthropic":
                return plan_with_claude(ev, tools, rule_hint=rule_hint), "anthropic", degraded
            return plan_with_sie(sie, ev, tools, trace_id=trace_id, rule_hint=rule_hint), "sie", degraded
        except Exception as exc:
            log.warning("planner %s failed: %s", provider, exc)
            degraded.append(f"planner.{provider}")
    return None, "rules", degraded
