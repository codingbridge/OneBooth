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
# Window title of hymn/display.html. Kept unique so book.html ("Display Lyrics")
# or the control pages are never mistaken for the projector display.
DISPLAY_WINDOW_TITLE = "Hymn Projector Display"

# taskkill exit code when no process matched (the message text is localized).
TASKKILL_NOT_FOUND = 128

PPT_KEYS = {
    "ppt_first": "home",
    "ppt_previous": "left",
    "ppt_next": "right",
    "ppt_last": "end",
}


class PptService:
    # What the console last put on the projector: "slides", "hymn" or None (unknown).
    # Switching windows by hand on the booth PC is not noticed.
    showing: Optional[str] = None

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

    _user32_dll = None

    @classmethod
    def _user32(cls):
        """A private user32 handle with HWND-safe signatures (leaves ctypes.windll as is)."""
        if cls._user32_dll is not None:
            return cls._user32_dll
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32")
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.FindWindowW.restype = wintypes.HWND
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        for name in ("SetForegroundWindow", "BringWindowToTop", "IsIconic"):
            getattr(user32, name).argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        cls._user32_dll = user32
        return user32

    def _force_foreground(self, hwnd) -> bool:
        """
        Bring hwnd to the front and report whether it really is the foreground window.

        This server runs in the background and usually did not receive the last
        input, so Windows' foreground lock refuses a plain SetForegroundWindow.
        Attaching to the current foreground thread and pressing ALT lifts it.
        """
        import ctypes

        user32 = self._user32()
        kernel32 = ctypes.windll.kernel32
        hwnd = int(hwnd)

        user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)  # SW_RESTORE / SW_SHOW
        if (user32.GetForegroundWindow() or 0) == hwnd:
            return True

        cur_tid = kernel32.GetCurrentThreadId()
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(fg_tid and fg_tid != cur_tid and user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            user32.keybd_event(0x12, 0, 0, 0)  # ALT down
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(0x12, 0, 2, 0)  # ALT up
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 3)  # HWND_TOPMOST
            user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 3)  # HWND_NOTOPMOST
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)

        for _ in range(10):
            if (user32.GetForegroundWindow() or 0) == hwnd:
                return True
            time.sleep(0.02)
        return False

    @staticmethod
    def _is_display_title(title: str) -> bool:
        """True for the hymn display window ("<title>" or "<title> - Google Chrome")."""
        return title == DISPLAY_WINDOW_TITLE or title.startswith(DISPLAY_WINDOW_TITLE + " - ")

    def activate_display_window(self) -> Optional[bool]:
        """
        None: no display window is open. True/False: one was found and
        bringing it to the front worked / failed.
        """
        if platform.system() != "Windows":
            return None

        try:
            import pygetwindow as gw
        except ImportError:
            print("pygetwindow is not installed.")
            return None

        found = False
        for win in gw.getAllWindows():
            if self._is_display_title(win.title):
                found = True
                try:
                    if self._force_foreground(win._hWnd):
                        return True
                except Exception as e:
                    print(f"Error activating window: {e}")
        return False if found else None

    def ppt_navigate_com(self, action_name: str) -> Tuple[str, int]:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            try:
                ppt = win32com.client.GetActiveObject("PowerPoint.Application")
            except pythoncom.com_error:
                return "PowerPoint is not open 找不到執行中的 PowerPoint", 404
            if ppt.SlideShowWindows.Count == 0:
                return "No slide show is running 找不到執行中的 PowerPoint 投影片放映", 404
            view = ppt.SlideShowWindows(1).View
            getattr(view, PPT_COM_METHODS[action_name])()
            total = ppt.ActivePresentation.Slides.Count
            return f"Slide {view.CurrentShowPosition} of {total} 第 {view.CurrentShowPosition} / {total} 張", 200
        finally:
            pythoncom.CoUninitialize()

    def ppt_navigate_keys(self, action_name: str) -> Tuple[str, int]:
        import pyautogui

        user32 = self._user32()
        hwnd = user32.FindWindowW("screenClass", None)
        if not hwnd:
            return "No slide show is running 找不到執行中的 PowerPoint 投影片放映", 404
        # Never send arrow keys unless the slide show really is in front.
        if not self._force_foreground(hwnd):
            return "Could not switch to the slide show 無法切換到 PowerPoint 投影片放映視窗，未傳送按鍵", 500
        time.sleep(0.1)
        pyautogui.press(PPT_KEYS[action_name])
        return "Slide changed 已切換投影片", 200

    def ppt_navigate(self, action_name: str) -> Tuple[str, int]:
        if platform.system() != "Windows":
            return "Slide control only works on Windows 投影片控制僅支援 Windows", 400
        try:
            return self.ppt_navigate_com(action_name)
        except ImportError:
            return self.ppt_navigate_keys(action_name)
        except Exception as e:
            return f"PowerPoint error 控制 PowerPoint 失敗：{e}", 500

    def goto_ppt(self) -> Tuple[str, int]:
        sys_plat = platform.system()
        if sys_plat == "Windows":
            hwnd = self._user32().FindWindowW("screenClass", None)
            if hwnd:
                if self._force_foreground(hwnd):
                    self.showing = "slides"
                    return "Showing slides 已顯示投影片", 200
                return "Could not switch to the slide show 無法切換到 PowerPoint 投影片放映視窗", 500

            found = False
            try:
                import pygetwindow as gw

                for win in gw.getAllWindows():
                    t = win.title.lower()
                    if "powerpoint" in t or "幻灯片" in t or "slide show" in t:
                        found = True
                        if self._force_foreground(win._hWnd):
                            return "PowerPoint is open, but the slide show has not started 已切換到 PowerPoint，但尚未開始放映", 200
            except Exception:
                pass
            if found:
                return "Could not switch to PowerPoint 無法切換到 PowerPoint 視窗", 500
            return "PowerPoint is not open 找不到執行中的 PowerPoint 視窗", 404

        elif sys_plat == "Darwin":
            subprocess.Popen(
                ["osascript", "-e", 'tell application "Microsoft PowerPoint" to activate']
            )
            self.showing = "slides"
            return "Showing slides 已顯示投影片", 200

        return "PowerPoint is not open 找不到執行中的 PowerPoint 視窗", 404

    def display_hymn(self, port: int = 5050) -> Tuple[str, int]:
        try:
            activated = self.activate_display_window()
            if activated:
                self.showing = "hymn"
                return "Showing hymn 已顯示詩歌", 200
            if activated is False:
                return "Could not switch to the hymn 無法切換到詩歌顯示視窗", 500

            # The version skips copies cached before the server sent Cache-Control.
            url = f"http://localhost:{port}/hymn/display.html?v=2"
            sys_plat = platform.system()
            if sys_plat == "Windows":
                subprocess.Popen(f'start chrome --kiosk "{url}"', shell=True)
            elif sys_plat == "Darwin":
                subprocess.Popen(["open", "-a", "Google Chrome", "--args", "--kiosk", url])
            else:
                import webbrowser

                webbrowser.open(url)
            self.showing = "hymn"
            return "Showing hymn 已顯示詩歌", 200
        except Exception as e:
            return f"Could not open Chrome 開啟瀏覽器失敗：{e}", 500

    def toggle_ppt_hymn(self, port: int = 5050) -> Tuple[str, int]:
        """Toggle between PowerPoint slide show and Hymn projection window."""
        sys_plat = platform.system()
        if sys_plat == "Windows":
            try:
                import pygetwindow as gw

                fg_hwnd = self._user32().GetForegroundWindow() or 0
                fg_title = ""
                for win in gw.getAllWindows():
                    if win._hWnd == fg_hwnd:
                        fg_title = win.title
                        break

                fg_lower = fg_title.lower()
                if "powerpoint" in fg_lower or "slide show" in fg_lower or "幻灯片" in fg_lower:
                    self._last_active_proj = "hymn"
                    return self.display_hymn(port)
                elif self._is_display_title(fg_title):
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
            return "This only works on Windows 關閉程式功能僅支援 Windows", 400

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
                    messages.append(f"{friendly_name} closed 已關閉")
                elif result.returncode == TASKKILL_NOT_FOUND:
                    messages.append(f"{friendly_name} was not open 未執行")
                else:
                    success = False
                    messages.append(f"Could not close {friendly_name} 關閉失敗：{stderr or stdout}")
            except Exception as e:
                success = False
                messages.append(f"Could not close {friendly_name} 關閉失敗：{e}")

        self.showing = None
        status_code = 200 if success else 500
        return "; ".join(messages), status_code

    def download_ppt(self, base_dir: str) -> Tuple[str, int]:
        if self.is_powerpoint_running():
            return "Close PowerPoint first, then try again 請關閉 PowerPoint 後再嘗試下載", 409

        # Runs in its own process: the first Google sign-in opens a browser and blocks.
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--download-ppt"]
        else:
            cmd = [sys.executable, "-m", "app.services.ppt_download"]

        try:
            subprocess.Popen(cmd, cwd=base_dir)
            self.showing = None  # the download closes Chrome, then opens the slides
            return "Downloading, the slides will open soon 正在下載，稍後會開啟投影片", 200
        except Exception as e:
            return f"Download could not start 無法開始下載：{e}", 500


# Global instance
ppt_service = PptService()
