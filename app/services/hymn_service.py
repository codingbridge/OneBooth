import os
import re
import threading
from collections import deque
from datetime import datetime
from typing import List, Optional, Tuple

from app.config import LYRICS_DIR

SCROLL_CMDS = {"up", "down", "top", "bottom", "hold-up", "hold-down", "stop"}


class HymnService:
    def __init__(self, default_num: str = "901"):
        self._lock = threading.Lock()
        self.lyrics_dir = LYRICS_DIR
        self._state = {"num": default_num, "seq": 0}
        self._scroll_events = deque(maxlen=100)
        self._history = deque(maxlen=10)
        if default_num:
            self._history.appendleft({
                "num": default_num,
                "time": datetime.now().strftime("%H:%M:%S"),
                "ip": "default",
            })

    def _next_seq(self) -> int:
        self._state["seq"] += 1
        return self._state["seq"]

    def set_hymn(self, num: str, ip: str = "unknown") -> Tuple[bool, str, dict]:
        clean_num = num.strip().upper()
        # 1-3 digits, optionally followed by 'B'; empty clears the display
        if clean_num and not re.fullmatch(r"\d{1,3}B?", clean_num):
            return False, "Invalid hymn number format", {}
        # display.html loads /lyrics/hymn<num>.html with leading zeros stripped;
        # refuse numbers without a lyrics file instead of projecting "File not found".
        if clean_num and clean_num.lstrip("0") not in self.get_valid_hymns():
            return False, f"Hymn {clean_num} not found", {}

        with self._lock:
            self._state["num"] = clean_num
            seq = self._next_seq()
            entry = {
                "num": clean_num,
                "time": datetime.now().strftime("%H:%M:%S"),
                "ip": ip,
            }
            self._history.appendleft(entry)
            payload = {
                "num": clean_num,
                "seq": seq,
                "history": list(self._history),
            }
        return True, "OK", payload

    def add_scroll(self, direction: str) -> Tuple[bool, str, dict]:
        if direction not in SCROLL_CMDS:
            return False, f"Invalid direction '{direction}'", {}

        with self._lock:
            seq = self._next_seq()
            self._scroll_events.append((seq, direction))
            payload = {"seq": seq, "cmd": direction}
        return True, "OK", payload

    def get_state(self, since: Optional[int] = None) -> dict:
        with self._lock:
            seq = self._state["seq"]
            events = []
            if since is not None and since <= seq:
                events = [{"seq": n, "cmd": c} for n, c in self._scroll_events if n > since]
            return {
                "num": self._state["num"],
                "seq": seq,
                "events": events,
            }

    def get_history(self) -> List[dict]:
        with self._lock:
            return list(self._history)

    def get_displaynum_text(self) -> str:
        with self._lock:
            return self._state["num"]

    def get_valid_hymns(self) -> List[str]:
        nums = []
        lyrics_path = str(self.lyrics_dir)
        try:
            if os.path.exists(lyrics_path):
                for name in os.listdir(lyrics_path):
                    m = re.fullmatch(r"hymn(\d{1,3}B?)\.html", name, re.IGNORECASE)
                    if m:
                        nums.append(m.group(1).upper())
        except OSError:
            pass

        def sort_key(n: str):
            base = int(n.rstrip("B"))
            return (base, n)

        nums.sort(key=sort_key)
        return nums


# Global instance
hymn_service = HymnService()
