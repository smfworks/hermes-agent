"""Corrupt post-swap hand-offs must not crash the legacy continuation forever."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from hermes_cli.update_handoff import (
    _continue_legacy_post_swap,
    read_handoff,
    write_handoff,
)


def test_read_handoff_rejects_truncated_json(tmp_path: Path) -> None:
    path = tmp_path / "post_swap_1.json"
    path.write_text('{"receipt": "trun', encoding="utf-8")
    with pytest.raises(ValueError, match="corrupt or truncated") as raised:
        read_handoff(path)
    assert not (raised.value.__cause__ is None)
    assert path.is_file()


def test_write_handoff_publishes_complete_json(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("hermes_constants.get_default_hermes_root", lambda: tmp_path)
    path = write_handoff({"ok": True, "n": 1})
    assert (
        path == tmp_path / "logs" / "update_receipts" / f"post_swap_{os.getpid()}.json"
    )
    assert json.loads(path.read_text(encoding="utf-8")) == {"ok": True, "n": 1}
    assert list(path.parent.glob("*.tmp")) == []


def test_killed_writer_does_not_publish_truncated_handoff(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr("hermes_constants.get_default_hermes_root", lambda: tmp_path)

    def boom(_src, _dst):
        raise OSError("killed before publish")

    monkeypatch.setattr("hermes_cli.update_handoff.os.replace", boom)
    with pytest.raises(OSError, match="killed before publish"):
        write_handoff({"ok": True})
    receipts = tmp_path / "logs" / "update_receipts"
    assert list(receipts.glob("post_swap_*.json")) == []
    assert list(receipts.glob("*.tmp")) == []


def test_legacy_continuation_quarantines_corrupt_handoff(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "post_swap_9.json"
    path.write_text('{"receipt": "trun', encoding="utf-8")
    code = _continue_legacy_post_swap(path, argv_tail=["--yes"])
    assert code == 1
    assert not path.exists()
    quarantined = tmp_path / "post_swap_9.json.corrupt"
    assert quarantined.read_text(encoding="utf-8").startswith('{"receipt"')
    out = capsys.readouterr().out
    assert "corrupt or truncated" in out
    assert str(quarantined) in out

    retry = _continue_legacy_post_swap(path, argv_tail=["--yes"])
    assert retry == 1
    retry_out = capsys.readouterr().out
    assert "Could not read post-swap hand-off" in retry_out
    assert "JSONDecodeError" not in retry_out


def test_legacy_continuation_still_runs_valid_handoff(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "post_swap_ok.json"
    path.write_text(
        json.dumps({"gateway_mode": False, "receipt": {"update_id": "x"}}),
        encoding="utf-8",
    )
    seen: dict = {}

    def fake_run(request):
        seen["request"] = request
        return 0, None

    monkeypatch.setattr("hermes_cli._old_updater._run_child", fake_run)
    code = _continue_legacy_post_swap(path, argv_tail=[])
    assert code == 0
    assert not path.exists()
    assert seen["request"]["receipt"]["update_id"] == "x"
    assert not (tmp_path / "post_swap_ok.json.corrupt").exists()
