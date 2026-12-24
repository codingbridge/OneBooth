import json
import shutil
import hashlib
import os
import sys
import io
import pickle
import subprocess
import re
from datetime import datetime
import platform

from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

import webbrowser
import time 
import pyautogui
import fitz  # PyMuPDF
from pptx import Presentation
from pptx.util import Inches

# ======================
# 配置区（你只需要改这里）
# ======================
SCOPES = ['https://www.googleapis.com/auth/drive.readonly']

BASE_DIR = (
    os.path.dirname(os.path.abspath(sys.executable))
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)

DEFAULTS = {
    "drive_folder_id": "1KOApbFcXt-k2I3DoPz44uumle_Lfld6Q",
    # Drive's "name contains" matches word prefixes, so keep these specific:
    # a bare "ch" would also match Church, Christmas, Chapel, ...
    "keywords": ["chin", "chinese", "chn"],
    "download_folder": r"C:\Apps\WeeklyPPT",
    "hymn_files": ["hymn902.html", "hymn905.html"],
    "lyrics_dir": "../lyrics",
}


def load_settings():
    """Defaults above, overridden by any matching keys in config.json (shared with app.py)."""
    cfg = dict(DEFAULTS)
    try:
        with open(os.path.join(BASE_DIR, "config.json"), encoding="utf-8") as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return cfg


def resolve_lyrics_folder(raw_path: str) -> str:
    expanded = os.path.expanduser(raw_path)
    if os.path.isabs(expanded):
        return os.path.abspath(expanded)
    return os.path.abspath(os.path.join(BASE_DIR, expanded))


SETTINGS = load_settings()
FOLDER_ID = SETTINGS["drive_folder_id"]
KEYWORDS = SETTINGS["keywords"]
DOWNLOAD_FOLDER = SETTINGS["download_folder"]
LYRICS_FOLDER = resolve_lyrics_folder(SETTINGS["lyrics_dir"])

def normalize_filename(filename):
    """
    Remove spaces and non-English characters from the filename.
    Keeps only alphanumeric characters and the extension.
    If non-ASCII letters were dropped (e.g. Chinese names), a short hash of the
    original name is appended so different files don't collapse to the same name.
    """
    name, ext = os.path.splitext(filename)
    # Remove everything except a-z, A-Z, 0-9
    ascii_name = re.sub(r'[^a-zA-Z0-9]', '', name)
    dropped_non_ascii = bool(re.search(r'[^\x00-\x7f]', name))
    if not ascii_name or dropped_non_ascii:
        digest = hashlib.md5(name.encode('utf-8')).hexdigest()[:8]
        ascii_name = (ascii_name or "file") + "_" + digest
    return ascii_name + ext


def safe_local_name(drive_name, required_ext=None):
    """
    Turn a Drive file name into a plain file name that stays inside its folder.
    Drive allows '/' and '..' in names, so drop any directory part. With
    required_ext, force that extension so a file is never saved as e.g. '.bat'.
    """
    name = os.path.basename(str(drive_name).replace("\\", "/"))
    name = re.sub(r'[<>:"|?*\x00-\x1f]', '_', name).strip(' .')
    if name in ("", ".", ".."):
        name = "download"
    if required_ext and os.path.splitext(name)[1].lower() != required_ext:
        name = os.path.splitext(name)[0] + required_ext
    return name


def local_path_in(folder, name):
    """Join folder/name and refuse anything that resolves outside folder."""
    root = os.path.realpath(folder)
    path = os.path.realpath(os.path.join(root, name))
    if os.path.dirname(path) != root:
        raise ValueError(f"refusing to write outside {root}: {name!r}")
    return path


def drive_escape(value):
    """Escape a value for use inside a single-quoted Drive query string."""
    return value.replace("\\", "\\\\").replace("'", "\\'")

# ======================
# 认证
# ======================
def generate_token_for_account(account_name):
    token_path = os.path.join(BASE_DIR, f"token_{account_name}.pickle")

    flow = InstalledAppFlow.from_client_secrets_file(
        os.path.join(BASE_DIR, "credentials.json"),
        SCOPES
    )

    creds = flow.run_local_server(port=0)

    with open(token_path, "wb") as f:
        pickle.dump(creds, f)

    # print(f"✅ Saved token for {account_name} to {token_path}")

def authenticate(account_name="chn"):
    token_path = os.path.join(BASE_DIR, f'token_{account_name}.pickle')
    creds = None

    # The token file stores the user's access and refresh tokens, and is
    # created automatically when the authorization flow completes for the first time.

    if os.path.exists(token_path):
        with open(token_path, 'rb') as f:
            creds = pickle.load(f)

    # Expired access token: renew silently with the refresh token (no browser).
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            with open(token_path, 'wb') as f:
                pickle.dump(creds, f)
        except Exception as e:
            print(f"Token refresh failed: {e}")
            creds = None

    # Only fall back to the interactive browser sign-in if refresh wasn't possible.
    if not creds or not creds.valid:
        generate_token_for_account(account_name)
        with open(token_path, 'rb') as f:
            creds = pickle.load(f)

    return creds


# ======================
# 找最新文件
# ======================
def find_latest_pdf_file(service):
    return find_latest_file(service, mime_type='application/pdf')


def find_latest_pptx_file(service):
    return find_latest_file(service, mime_type='application/vnd.openxmlformats-officedocument.presentationml.presentation')


def find_latest_file(service, mime_type):
    query = f"'{FOLDER_ID}' in parents and mimeType='{mime_type}'"

    if KEYWORDS:
        kw_filter = " or ".join([f"name contains '{drive_escape(kw)}'" for kw in KEYWORDS])
        query += f" and ({kw_filter})"

    results = service.files().list(
        q=query,
        orderBy="modifiedTime desc",
        pageSize=1,
        fields="files(id, name, modifiedTime)"
    ).execute()

    files = results.get('files', [])

    if not files:
        print("❌ no file found.")
        return None

    file = files[0]
    print(f"✅ found: {file['name']}")

    return file
    
# ======================
# 下载文件
# ======================
def get_file_by_name(service, name):
    query = f"'{FOLDER_ID}' in parents and name = '{drive_escape(name)}'"

    results = service.files().list(
        q=query,
        orderBy="modifiedTime desc",
        pageSize=1,
        fields="files(id, name, modifiedTime)"
    ).execute()

    files = results.get('files', [])

    if not files:
        print("❌ no file found")
        return None

    file = files[0]
    print(f"✅ found: {file['name']}")

    return file

def download_html_file(service, file):
    if not os.path.exists(DOWNLOAD_FOLDER):
        os.makedirs(DOWNLOAD_FOLDER)

    local_name = safe_local_name(file['name'], '.html')
    file_path = local_path_in(DOWNLOAD_FOLDER, local_name)
    request = service.files().get_media(fileId=file['id'])
    
    # Use 'with' to ensure the file handle is closed before renaming
    with io.FileIO(file_path, 'wb') as fh:
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            status, done = downloader.next_chunk()
            print(f"⬇️ downloading: {int(status.progress() * 100)}%")

    print(f"✅ download finished: {file_path}")

    # Copy files to the sibling lyrics folder.
    os.makedirs(LYRICS_FOLDER, exist_ok=True)
    target_path = local_path_in(LYRICS_FOLDER, local_name)
    shutil.copy(file_path, target_path)
    print(f"✅ copied to: {target_path}")
        
    return file_path

def download_file(service, file, required_ext):
    if not os.path.exists(DOWNLOAD_FOLDER):
        os.makedirs(DOWNLOAD_FOLDER)

    file_path = local_path_in(DOWNLOAD_FOLDER, safe_local_name(file['name'], required_ext))
    request = service.files().get_media(fileId=file['id'])
    
    # Use 'with' to ensure the file handle is closed before renaming
    with io.FileIO(file_path, 'wb') as fh:
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            status, done = downloader.next_chunk()
            print(f"⬇️ downloading: {int(status.progress() * 100)}%")

    print(f"✅ download finished: {file_path}")

    # Normalize ONLY the filename part, not the entire path
    dir_name = os.path.dirname(file_path)
    old_name = os.path.basename(file_path)
    new_name = normalize_filename(old_name)
    new_file_path = os.path.join(dir_name, new_name)

    if file_path != new_file_path:
        try:
            # os.replace overwrites an existing target in one step
            os.replace(file_path, new_file_path)
            print(f"✅ renamed to: {new_file_path}")
            return new_file_path
        except PermissionError:
            # Target is locked (e.g. still open in PowerPoint); use the downloaded name instead.
            print(f"⚠️ could not replace {new_file_path} (in use); using {file_path}")
            return file_path
        
    return file_path


# ======================
# 打开 PowerPoint
# ======================

def open_ppt(file_path):
    system = platform.system()

    if system == "Windows":
        subprocess.Popen(f'start "" powerpnt /s "{file_path}"', shell=True)
    elif system == "Darwin":  # macOS
        subprocess.Popen(['open', file_path])
    else:  # Linux
        subprocess.Popen(['xdg-open', file_path])

def open_chrome(url):
    webbrowser.open(url)
    time.sleep(2)
    pyautogui.press('f11')

def convert_pdf_to_pptx(pdf_path):
    print(f"🔄 converyting PDF to PPTX: {pdf_path}")
    pptx_path = pdf_path.rsplit('.', 1)[0] + '.pptx'
    
    doc = fitz.open(pdf_path)
    prs = Presentation()
    
    if len(doc) > 0:
        # 尝试匹配第一页的比例
        page_rect = doc[0].rect
        prs.slide_width = Inches(page_rect.width / 72)
        prs.slide_height = Inches(page_rect.height / 72)
    
    for page in doc:
        # 将 PDF 页面渲染为图片 (使用 2 倍缩放提高清晰度)
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        img_data = pix.tobytes("png")
        img_stream = io.BytesIO(img_data)
        
        # 添加空白布局的幻灯片
        # layout 6 通常是空白布局
        slide_layout = prs.slide_layouts[6] 
        slide = prs.slides.add_slide(slide_layout)
        
        # 将图片添加到幻灯片并铺满
        slide.shapes.add_picture(img_stream, 0, 0, width=prs.slide_width, height=prs.slide_height)
        
    prs.save(pptx_path)
    doc.close()
    print(f"✅ success: {pptx_path}")
    return pptx_path

# ======================
# 主流程
# ======================
def main():
    creds = authenticate("chn")
    service = build('drive', 'v3', credentials=creds)

    # close all chrome windows
    if platform.system() == "Windows":
        subprocess.call('taskkill /F /IM chrome.exe', shell=True)
        
    for hymn_file in SETTINGS["hymn_files"]:
        file = get_file_by_name(service, hymn_file)
        if file is not None:
            download_html_file(service, file)

    # 1. 优先尝试查找 PPTX
    file = find_latest_pptx_file(service)
    if file:
        path = download_file(service, file, '.pptx')

    else:
        # 2. 如果没有 PPTX，则查找 PDF 并转换
        print("ℹ️ no PPTX found, search for PDF...")
        file = find_latest_pdf_file(service)
        if file:
            pdf_path = download_file(service, file, '.pdf')
            path = convert_pdf_to_pptx(pdf_path)
        else:
            print("❌ no file found")
            return

    # 3. 打开文件
    if path and os.path.exists(path):
        open_ppt(path)
    else:
        print("❌ file path is invalid.")
        return

    # time.sleep(3)
    # open_chrome("https://tca.to/newhymn/display.html")


if __name__ == '__main__':
    main()