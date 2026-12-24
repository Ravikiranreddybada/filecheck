"""One agent turn for one inbound WhatsApp message (plan 7.2, 7.4).

Limits: 6 tool calls a message, 20 messages a phone an hour. The customer token goes in MCP `_meta`.
If the LLM fails, the customer gets one fixed message with the web link and an alert is raised.
"""
import asyncio
import json
import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.brain import BrainDown, ToolCall, Turn, get_brain
from app.core import alerts, clock
from app.core.config import get_settings
from app.jobs.queue import enqueue
from app.models import Customer, Message

log = logging.getLogger("agent")
NOTICE = ("Hi! This is a demo of FileCheck. Do not send real personal data. We use your file only to make your "
          "order, never for AI training, and delete it 24 hours after an unpaid order or 7 days after delivery. "
          "Adults only. By sending a file you agree to this. Payments are in test mode.")
FALLBACK = "Our assistant is busy right now. You can order on the web instead: {url}"
LIMIT_TEXT = "You've sent many messages. Please wait a little, or order on the web: {url}"
HISTORY = 8


def say(db: Session, customer: Customer, text: str) -> None:
    enqueue(db, "wa_send", {"customer_id": customer.id, "text": text, "file_id": None})


def _history(db: Session, customer: Customer, before_id: str) -> list[Turn]:
    rows = list(db.scalars(select(Message).where(Message.customer_id == customer.id, Message.id != before_id)
                           .order_by(Message.created_at.desc()).limit(HISTORY)))
    return [Turn("user" if m.direction == "in" else "model", m.text_masked) for m in reversed(rows) if m.text_masked]


def handle(db: Session, customer: Customer, message: Message, inbox_file_id: str | None) -> str:
    """Returns what was done: notice, limited, replied, fallback."""
    s = get_settings()
    if customer.notice_sent_at is None:
        customer.notice_sent_at = clock.now()
        say(db, customer, NOTICE)
    hour_ago = clock.now() - timedelta(hours=1)
    count = db.scalar(select(func.count()).select_from(Message).where(
        Message.customer_id == customer.id, Message.direction == "in", Message.created_at > hour_ago))
    if count > s.agent_messages_per_hour:
        if count == s.agent_messages_per_hour + 1:
            say(db, customer, LIMIT_TEXT.format(url=s.public_url))
        return "limited"

    text = message.text_masked + (" [file attached]" if inbox_file_id else "")
    turns = _history(db, customer, message.id) + [Turn("user", text)]
    from app.mcp.server import mint_token

    token = mint_token(customer.id, inbox_file_id)
    db.commit()  # the MCP tools use their own sessions; they must see the inbox file and the notice
    try:
        reply = asyncio.run(_loop(turns, token, s.agent_max_tool_calls))
    except Exception as raised:  # noqa: BLE001 - only BrainDown is handled; anything else goes back up
        e = _brain_down(raised)
        if e is None:
            raise
        log.warning("llm down: %s", e)
        alerts.raise_alert(db, "ai_limit", "ai:down", f"The agent LLM failed: {e}. Customers get the web link.")
        say(db, customer, FALLBACK.format(url=s.public_url))
        return "fallback"
    say(db, customer, reply)
    return "replied"


def _brain_down(e: BaseException) -> BrainDown | None:
    """The MCP client runs in a task group, so a BrainDown can arrive wrapped in an ExceptionGroup."""
    if isinstance(e, BrainDown):
        return e
    if isinstance(e, BaseExceptionGroup):
        for inner in e.exceptions:
            found = _brain_down(inner)
            if found is not None:
                return found
    return None


async def _loop(turns: list[Turn], token: str, max_calls: int) -> str:
    from app.mcp.server import TOKEN_KEY

    brain = get_brain()
    async with _client() as client:
        listed = await client.list_tools()
        tools = [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
                 for t in listed.tools]
        calls = 0
        while True:
            reply = brain.step(turns, tools)
            if not reply.calls:
                return reply.text
            for call in reply.calls:
                calls += 1
                if calls > max_calls:
                    return "Sorry, that took too many steps. Please try again in simpler words, or ask for staff."
                result = await _call(client, call, {TOKEN_KEY: token})
                turns.append(Turn("call", call=call))
                turns.append(Turn("tool", call=call, result=result))


async def _call(client, call: ToolCall, meta: dict) -> dict:
    r = await client.call_tool(call.name, call.args, meta=meta)
    texts = [c.text for c in r.content if getattr(c, "type", "") == "text"]
    if r.is_error:
        return {"error": "The tool failed. " + " ".join(texts)[:200]}
    try:
        return json.loads(texts[0]) if texts else {}
    except json.JSONDecodeError:
        return {"result": texts[0][:500]}


def _client():
    from mcp import Client

    url = get_settings().mcp_url
    if url:
        return Client(url)
    from app.mcp.server import server

    return Client(server)
