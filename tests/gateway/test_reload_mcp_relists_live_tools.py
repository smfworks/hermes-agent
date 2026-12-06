"""An explicit gateway ``reload.mcp`` re-lists tools on servers that stay connected.

Reconcile only connects servers that are not live and tears down servers whose config
changed. A server-side tool change (same config, more tools) used to stay invisible until
the server was disabled and enabled again. The config watcher (a call that names ``rev``)
must not pay that tools/list cost on every poll.
"""
import asyncio
from contextlib import nullcontext
from types import SimpleNamespace


def _connection():
    return SimpleNamespace(
        actor=SimpleNamespace(capabilities={"session:control"}),
        authority=SimpleNamespace(
            profile_id="/tmp/paula-164286",
            runner=SimpleNamespace(
                config=SimpleNamespace(multiplex_profiles=False),
                _mcp_reload_refresh_cached_agents=lambda *args, **kwargs: None,
            ),
        ),
    )


def _patch_discovery(monkeypatch, calls):
    from tools.mcp import manager as discovery

    monkeypatch.setattr("tools.mcp.auth.suppress_interactive_oauth", lambda: nullcontext())
    monkeypatch.setattr(discovery, "retry_mcp_connections_now", lambda: calls.append("retry"))
    monkeypatch.setattr(
        discovery,
        "reconcile_mcp_servers_with_config",
        lambda: calls.append("reconcile") or {"removed": [], "added": [], "pending": []},
    )
    monkeypatch.setattr(discovery, "mcp_servers_not_connected", list)
    monkeypatch.setattr(discovery, "mcp_servers_ready", lambda: ["entitled"])
    monkeypatch.setattr(
        "tools.mcp.runtime.wake_disconnected_mcp_servers",
        lambda: calls.append("wake"),
    )
    monkeypatch.setattr(
        "tools.mcp.runtime.refresh_live_mcp_server_tools",
        lambda: calls.append("refresh"),
    )


def test_explicit_reload_relists_tools_on_an_unchanged_live_server(monkeypatch):
    from gateway import session_ancillary

    calls = []
    _patch_discovery(monkeypatch, calls)

    async def _no_commit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(session_ancillary, "_commit_session_mcp", _no_commit)
    result = asyncio.run(session_ancillary.reload_mcp(
        _connection(),
        SimpleNamespace(session_id="s1"),
        {"session_id": "s1", "confirm": True},
    ))
    assert result["status"] == "reloaded"
    assert calls == ["retry", "reconcile", "wake", "refresh"]


def test_config_watcher_reload_does_not_relist_live_tools(monkeypatch):
    from gateway import session_ancillary

    calls = []
    _patch_discovery(monkeypatch, calls)

    async def _no_commit(*_args, **_kwargs):
        return None

    async def _held(*_args, **_kwargs):
        return "rev-1"

    monkeypatch.setattr(session_ancillary, "_commit_session_mcp", _no_commit)
    monkeypatch.setattr(session_ancillary, "_held_mcp_rev", _held)
    result = asyncio.run(session_ancillary.reload_mcp(
        _connection(),
        SimpleNamespace(session_id="s1"),
        {"session_id": "s1", "confirm": True, "rev": "rev-1"},
    ))
    assert result["status"] == "reloaded"
    assert calls == ["reconcile"]
    assert "refresh" not in calls
