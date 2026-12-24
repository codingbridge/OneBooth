import os
import platform
import subprocess
import sys
import time
from typing import Optional, Tuple

PPT_COM_METHODS = {
    "ppt_first": "First",
    "ppt_previous": "Previous",
    "ppt_next": "Next",
    "ppt_last": "Last",
}
PPT_KEYS = {
    "ppt_first": "home",
    "ppt_previous": "left",
    "ppt_next": "right",
    "ppt_last": "end",
}


class PptService:
    def is_powerpoint_running(self) -> bool:
        if platform.system() != "Windows":
            return False
        try:
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq POWERPNT.EXE"],
                capture_output=True,
                text=True,
                check=False,
            )
            return "POWERPNT.EXE" in result.stdout.upper()
        except OSError:
            return False

    def activate_window(self, title_substring: str) -> bool:
        if platform.system() != "Windows":
            return False

        try:
            import ctypes
            import pygetwindow as gw

            user32 = ctypes.windll.user32

            for win in gw.getAllWindows():
                if title_substring.lower() in win.title.lower():
                    try:
                        hwnd = win._hWnd
                        user32.keybd_event(0x12, 0, 0, 0)  # ALT down
                        user32.SetForegroundWindow(hwnd)
                        user32.keybd_event(0x12, 0, 2, 0)  # ALT up

                        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 3)  # HWND_TOPMOST
                        user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 3)  # HWND_NOTOPMOST
                        user32.ShowWindow(hwnd, 5)  # SW_SHOW
                    except Exception as e:
                        print(f"Error activating window: {e}")
                    return True
        except ImportError:
            print("pygetwindow is not installed.")
        return False

    def ppt_navigate_com(self, action_name: str) -> Tuple[str, int]:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            try:
                ppt = win32com.client.GetActiveObject("PowerPoint.Application")
            except pythoncom.com_error:
                return "找不到正在运行的 PowerPoint", 404
            if ppt.SlideShowWindows.Count == 0:
                return "找不到正在运行的 PowerPoint 幻灯片放映", 404
            view = ppt.SlideShowWindows(1).View
            getattr(view, PPT_COM_METHODS[action_name])()
            total = ppt.ActivePresentation.Slides.Count
            return f"第 {view.CurrentShowPosition} / {total} 张", 200
        finally:
            pythoncom.CoUninitialize()

    def ppt_navigate_keys(self, action_name: str) -> Tuple[str, int]:
        import ctypes
        import pyautogui

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW("screenClass", None)
        if not hwnd:
            return "找不到正在运行的 PowerPoint 幻灯片放映", 404
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.1)
        pyautogui.press(PPT_KEYS[action_name])
        return "已切换幻灯片", 200

    def ppt_navigate(self, action_name: str) -> Tuple[str, int]:
        if platform.system() != "Windows":
            return "PPT 幻灯片控制目前仅支持 Windows", 400
        try:
            return self.ppt_navigate_com(action_name)
        except ImportError:
            return self.ppt_navigate_keys(action_name)
        except Exception as e:
            return f"控制 PowerPoint 失败：{e}", 500

    def goto_ppt(self) -> Tuple[str, int]:
        sys_plat = platform.system()
        if sys_plat == "Windows":
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW("screenClass", None)
            if hwnd:
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
                return "已切换到 PowerPoint 幻灯片放映", 200

            try:
                import pygetwindow as gw

                for title in gw.getAllTitles():
                    t = title.lower()
                    if "powerpoint" in t or "幻灯片" in t or "slide show" in t:
                        win = gw.getWindowsWithTitle(title)[0]
                        win.restore()
                        win.activate()
                        return "已切换到 PowerPoint 编辑器", 200
            except Exception:
                pass
            return "找不到正在运行的 PowerPoint 窗口", 404

        elif sys_plat == "Darwin":
            subprocess.Popen(
                ["osascript", "-e", 'tell application "Microsoft PowerPoint" to activate']
            )
            return "已切换到 PowerPoint (macOS)", 200

        return "找不到正在运行的 PowerPoint 窗口", 404

    def display_hymn(self, port: int = 5050) -> Tuple[str, int]:
        try:
            success = self.activate_window("tca.to/newhymn") or self.activate_window(
                "Display Lyrics"
            )
            if success:
                return "已切换到现有的诗歌显示窗口", 200

            url = f"http://localhost:{port}/hymn/display.html"
            sys_plat = platform.system()
            if sys_plat == "Windows":
                subprocess.Popen(f'start chrome --kiosk "{url}"', shell=True)
            elif sys_plat == "Darwin":
                subprocess.Popen(["open", "-a", "Google Chrome", "--args", "--kiosk", url])
            else:
                import webbrowser

                webbrowser.open(url)
            return "已打开新的诗歌显示窗口", 200
        except Exception as e:
            return f"打开浏览器失败：{e}", 500

    def toggle_ppt_hymn(self, port: int = 5050) -> Tuple[str, int]:
        """Toggle between PowerPoint slide show and Hymn projection window."""
        sys_plat = platform.system()
        if sys_plat == "Windows":
            try:
                import ctypes
                import pygetwindow as gw

                user32 = ctypes.windll.user32
                fg_hwnd = user32.GetForegroundWindow()
                fg_title = ""
                for win in gw.getAllWindows():
                    if win._hWnd == fg_hwnd:
                        fg_title = win.title.lower()
                        break

                if "powerpoint" in fg_title or "slide show" in fg_title or "幻灯片" in fg_title:
                    self._last_active_proj = "hymn"
                    return self.display_hymn(port)
                elif "lyrics" in fg_title or "chrome" in fg_title or "hymn" in fg_title or "诗歌" in fg_title:
                    self._last_active_proj = "ppt"
                    return self.goto_ppt()
            except Exception:
                pass

        last = getattr(self, "_last_active_proj", "ppt")
        if last == "ppt":
            self._last_active_proj = "hymn"
            return self.display_hymn(port)
        else:
            self._last_active_proj = "ppt"
            return self.goto_ppt()

    def kill_tasks(self) -> Tuple[str, int]:
        if platform.system() != "Windows":
            return "关闭进程功能仅支持 Windows", 400

        processes = [
            ("POWERPNT.EXE", "PowerPoint"),
            ("chrome.exe", "Chrome"),
        ]
        messages = []
        success = True

        for proc_name, friendly_name in processes:
            try:
                result = subprocess.run(
                    ["taskkill", "/f", "/im", proc_name],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                stderr = (result.stderr or "").strip()
                stdout = (result.stdout or "").strip()

                if result.returncode == 0:
                    messages.append(f"已关闭 {friendly_name} 进程")
                elif (
                    "not found" in stderr.lower()
                    or "no instance" in stderr.lower()
                    or "not running" in stderr.lower()
                ):
                    messages.append(f"{friendly_name} 未运行")
                else:
                    success = False
                    messages.append(f"关闭 {friendly_name} 进程失败：{stderr or stdout}")
            except Exception as e:
                success = False
                messages.append(f"关闭 {friendly_name} 进程时发生异常：{e}")

        status_code = 200 if success else 500
        return "; ".join(messages), status_code

    def download_ppt(self, base_dir: str) -> Tuple[str, int]:
        if self.is_powerpoint_running():
            return "请关闭 PowerPoint 后再尝试下载。", 409

        if getattr(sys, "frozen", False):
            try:
                subprocess.Popen([sys.executable, "--download-ppt"], cwd=base_dir)
                return "已开始下载并打开 PPT……", 200
            except Exception as e:
                return f"运行下载脚本失败：{e}", 500

        script_path = os.path.join(base_dir, "auto_download_ppt.py")
        if not os.path.exists(script_path):
            return f"找不到下载脚本：{script_path}", 404

        try:
            subprocess.Popen([sys.executable, script_path], cwd=base_dir)
            return "已开始下载并打开 PPT……", 200
        except Exception as e:
            return f"运行下载脚本失败：{e}", 500


# Global instance
ppt_service = PptService()
