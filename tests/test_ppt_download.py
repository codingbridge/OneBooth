"""Drive file names must never write outside the download folder (app/services/ppt_download.py)."""

import importlib
import os
import sys
import types

import pytest

# ppt_download imports Google/Office libraries at module level; stub any that
# aren't installed so the pure path helpers can be tested anywhere.
_STUBS = {
    "googleapiclient.discovery": {"build": None},
    "googleapiclient.http": {"MediaIoBaseDownload": None},
    "google_auth_oauthlib.flow": {"InstalledAppFlow": None},
    "google.auth.transport.requests": {"Request": None},
    "pyautogui": {},
    "fitz": {},
    "pptx": {"Presentation": None},
    "pptx.util": {"Inches": None},
}


@pytest.fixture(scope="module")
def adp():
    saved = dict(sys.modules)
    for name, attrs in _STUBS.items():
        try:
            importlib.import_module(name)
        except ImportError:
            parts = name.split(".")
            for i in range(1, len(parts) + 1):
                sys.modules.setdefault(".".join(parts[:i]), types.ModuleType(".".join(parts[:i])))
            for k, v in attrs.items():
                setattr(sys.modules[name], k, v)
    try:
        yield importlib.import_module("app.services.ppt_download")
    finally:
        for name in set(sys.modules) - set(saved):
            del sys.modules[name]


@pytest.mark.parametrize("drive_name, expected", [
    ("ch/../../../Users/u/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/ch.bat", "ch.pptx"),
    ("a\\..\\..\\evil.pptx", "evil.pptx"),
    ("..", "download.pptx"),
    ("x.pptx:stream", "x.pptx"),
    ("主日 Chinese.pptx", "主日 Chinese.pptx"),
])
def test_safe_local_name(adp, drive_name, expected):
    assert adp.safe_local_name(drive_name, ".pptx") == expected


def test_local_path_in_refuses_escape(adp, tmp_path):
    inside = adp.local_path_in(str(tmp_path), "deck.pptx")
    assert os.path.dirname(inside) == os.path.realpath(tmp_path)
    with pytest.raises(ValueError):
        adp.local_path_in(str(tmp_path), "../deck.pptx")


def test_keywords_do_not_include_bare_ch(adp):
    assert "ch" not in adp.DEFAULTS["keywords"]


def test_credentials_are_found_in_the_project_root(adp):
    # Google sign-in files (credentials.json, token_chn.pickle) and config.json must still be
    # looked up where they were before the script moved into app/services/.
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert os.path.realpath(adp.BASE_DIR) == os.path.realpath(project_root)
