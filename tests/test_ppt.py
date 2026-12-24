"""PowerPoint / window actions and ppt_service helpers."""

import subprocess
import sys
from unittest import mock

from app.config import NEWHYMN_DIR
from app.services.ppt_service import DISPLAY_WINDOW_TITLE, ppt_service


def test_ppt_action_endpoints(client):
    # Window / display actions
    assert client.post("/api/action/display_hymn").status_code in (200, 500)
    assert client.post("/api/action/goto_ppt").status_code in (200, 404)
    assert client.post("/api/action/invalid_action_xyz").status_code == 404


def test_kill_tasks_not_running_on_localized_windows_is_not_an_error():
    # Chinese Windows prints a translated message; exit code 128 means "not found".
    not_found = subprocess.CompletedProcess([], 128, "", '错误: 没有找到进程 "POWERPNT.EXE"。')
    killed = subprocess.CompletedProcess([], 0, "成功: 已终止进程。", "")
    with mock.patch("app.services.ppt_service.platform.system", return_value="Windows"), \
            mock.patch("app.services.ppt_service.subprocess.run", side_effect=[not_found, killed]):
        msg, code = ppt_service.kill_tasks()
    assert code == 200
    assert "PowerPoint was not open 未執行" in msg


def test_kill_tasks_real_failure_is_reported():
    denied = subprocess.CompletedProcess([], 1, "", "错误: 拒绝访问。")
    with mock.patch("app.services.ppt_service.platform.system", return_value="Windows"), \
            mock.patch("app.services.ppt_service.subprocess.run", return_value=denied):
        _, code = ppt_service.kill_tasks()
    assert code == 500


def test_only_the_projector_display_matches():
    page = (NEWHYMN_DIR / "display.html").read_text(encoding="utf-8")
    assert f"<title>{DISPLAY_WINDOW_TITLE}</title>" in page
    assert ppt_service._is_display_title(f"{DISPLAY_WINDOW_TITLE} - Google Chrome")
    for other in ("Display Lyrics - Google Chrome", "Hymnary Remote - Google Chrome",
                  "TCAT Audio & Media Control - Google Chrome"):
        assert not ppt_service._is_display_title(other), other


def test_download_ppt_runs_the_download_module(tmp_path):
    with mock.patch.object(ppt_service, "is_powerpoint_running", return_value=False), \
            mock.patch("app.services.ppt_service.subprocess.Popen") as popen:
        _, code = ppt_service.download_ppt(str(tmp_path))
    assert code == 200
    popen.assert_called_once_with([sys.executable, "-m", "app.services.ppt_download"], cwd=str(tmp_path))
