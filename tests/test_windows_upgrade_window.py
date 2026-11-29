from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools import verify_rebuilt_windows_upgrade as verifier


@pytest.mark.parametrize("close_main", [True, False])
def test_candidate_upgrade_waits_for_its_main_window(monkeypatch, close_main):
    elapsed = 0.0
    temporary = 101
    main = 102
    app = Mock(pid=1234, returncode=None)
    app.__enter__ = Mock(return_value=app)
    app.__exit__ = Mock(return_value=False)
    app.poll.side_effect = lambda: app.returncode

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    def enumerate_windows(callback, _):
        callback(temporary, 0)
        if elapsed >= 4:
            callback(main, 0)

    def get_pid(_, pointer):
        verifier.ctypes.cast(pointer, verifier.ctypes.POINTER(verifier.wintypes.DWORD))[0] = app.pid

    def get_title(window, buffer, _):
        buffer.value = (verifier.LEGACY_MAIN_WINDOW_TITLE if window == temporary
                        else verifier.CANDIDATE_MAIN_WINDOW_TITLE)

    def post_message(window, *_):
        assert window == main
        if close_main:
            app.returncode = 0
        return True

    user32 = SimpleNamespace(
        EnumWindows=Mock(side_effect=enumerate_windows),
        GetWindowThreadProcessId=Mock(side_effect=get_pid),
        GetWindowTextW=Mock(side_effect=get_title),
        IsWindowVisible=Mock(return_value=True),
        PostMessageW=Mock(side_effect=post_message),
    )
    monkeypatch.setattr(verifier.ctypes, "WinDLL", lambda *args, **kwargs: user32, raising=False)
    monkeypatch.setattr(verifier.ctypes, "WINFUNCTYPE", lambda *args: lambda callback: callback, raising=False)
    monkeypatch.setattr(verifier, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=sleep))
    monkeypatch.setattr(verifier.subprocess, "Popen", Mock(return_value=app))
    evidence = {}

    if close_main:
        verifier.launch_and_close(Path("UEBench.exe"), verifier.CANDIDATE_MAIN_WINDOW_TITLE, evidence)
        assert evidence["exit_code"] == 0
        assert evidence["close_posts"] == 1
        user32.PostMessageW.assert_called_once_with(main, 0x0010, 0, 0)
        app.terminate.assert_not_called()
    else:
        with pytest.raises(RuntimeError, match="did not close normally"):
            verifier.launch_and_close(Path("UEBench.exe"), verifier.CANDIDATE_MAIN_WINDOW_TITLE, evidence)
        assert evidence["exit_code"] is None
        assert evidence["elapsed_seconds"] == 24
        app.terminate.assert_called_once_with()

    assert evidence["main_window_after_seconds"] == 4
    assert set(evidence["visible_titles"]) == {verifier.LEGACY_MAIN_WINDOW_TITLE, verifier.CANDIDATE_MAIN_WINDOW_TITLE}
