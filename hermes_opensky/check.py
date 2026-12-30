"""Smoke test with synthetic session metadata. No chat or model calls."""

from hermes_cli.plugins import discover_plugins
from hermes_cli.config import load_config
from hermes_cli.tools_config import _get_platform_tools
from tools.registry import registry
from gateway.session_context import set_session_vars, clear_session_vars
import json
import sys

discover_plugins()
tool = "opensky_desktop"
entry = registry.get_entry(tool)
assert entry, "tool missing"
assert registry.get_schema(tool)["name"] == tool
print("plugin registered")
tools = _get_platform_tools(load_config(), "telegram")
print("Telegram enabled:", entry.toolset in tools)
assert entry.toolset in tools
from model_tools import get_tool_definitions

names = [
    s["function"]["name"]
    for s in get_tool_definitions(
        enabled_toolsets=sorted(tools), quiet_mode=True, skip_tool_search_assembly=True
    )
]
assert tool in names, "tool missing from model definitions"
print("Telegram model tool list OK")
module = sys.modules[entry.handler.__module__]
sent = []


def collect(request):
    sent.append(request)
    return {"mode": "Observe"}


module.exchange = collect


def invoke(session="one", args=None):
    return json.loads(registry.dispatch(tool, args or {"action": "status"}, session_id=session))


assert "error" in invoke()


def run(platform="telegram", kind="dm", chat="11111", user="11111", thread="1", sid="one"):
    tokens = set_session_vars(
        platform=platform,
        chat_id=chat,
        chat_type=kind,
        user_id=user,
        thread_id=thread,
        session_key="fixture",
        session_id=sid,
    )
    try:
        return invoke(sid)
    finally:
        clear_session_vars(tokens)


assert "error" in run(platform="discord")
assert "error" in run(kind="group")
assert "error" in run(chat="22222")
assert not sent
for kw in [{}, {"thread": "2"}, {"sid": "two"}, {"chat": "33333", "user": "33333"}]:
    assert run(**kw)["mode"] == "Observe"
assert len(set(m["owner"] for m in sent)) == 4
assert "error" in invoke()
print("context checks passed")
