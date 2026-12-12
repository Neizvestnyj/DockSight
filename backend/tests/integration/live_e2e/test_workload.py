import runpy
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest

from docksight.adapters.outbound.docker.mapping import parse_logs
from docksight.application.redaction import Redactor
from tests.integration.live_e2e.lab import ROOT


@pytest.mark.parametrize("dense", [False, True])
def test_opt_in_startup_history_fills_one_bounded_automatic_log_read(
    dense: bool, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    namespace = runpy.run_path(str(ROOT / "examples/live-e2e/workload.py"))
    emit = cast(Callable[[], None], namespace["startup_history"])
    monkeypatch.setenv("DOCKSIGHT_E2E_DENSE_LOGS", "1" if dense else "0")
    emit()
    output = capsys.readouterr().out
    if not dense:
        assert output == ""
        return
    assert 4096 < len(output.encode()) < 10000
    assert "trace_id=" in output and "2026-10-31T" in output
    timestamp = "2026-10-31T10:12:59Z"
    raw = "".join(f"{timestamp} {line}\n" for line in output.splitlines()).encode()
    batch = parse_logs(raw, Redactor(), 4096, 200)
    assert batch.truncated
    retained_bytes = sum(len(timestamp) + len(row.message.encode()) + 2 for row in batch.entries)
    assert 3800 <= retained_bytes <= 4096


def test_bootstrap_retry_saves_initialization_then_resumes_on_next_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    namespace = runpy.run_path(str(ROOT / "examples/live-e2e/workload.py"))
    run = cast(Callable[[], None], namespace["main"])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["workload.py", "bootstrap-retry"])
    with pytest.raises(SystemExit) as failure:
        run()
    assert failure.value.code == 1
    assert (tmp_path / "initialization.complete").is_file()
    assert not (tmp_path / "ready").exists()
    output = capsys.readouterr().out
    assert "First-run initialization completed" in output and "The next start can resume" in output

    with monkeypatch.context() as patch:
        patch.setattr(time, "sleep", Mock(side_effect=RuntimeError("reached the ready loop")))
        with pytest.raises(RuntimeError, match="reached the ready loop"):
            run()
    assert (tmp_path / "ready").is_file()
    assert "Startup resumed" in capsys.readouterr().out
