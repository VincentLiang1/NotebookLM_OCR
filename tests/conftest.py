"""全測試共用的隔離（共同標準「測試絕不碰真實資料」的第二道保險，2026-12-12 加）。

第一道是程式本身：落地位置都走共用包、每次呼叫才讀環境變數（`tests/test_paths.py` 守）。
但那只保證「導得開」，不保證「每條測試都記得導」——只要有一條測試忘了 `setenv`，
皮膚快取就寫進**開發者自己的** `%LOCALAPPDATA%`、紀錄檔寫進專案底下的 `logs\\`，
而且跑完不會清、也沒有任何錯誤訊息。這裡把它們一律換成暫存資料夾，忘了的那條碰到的也是假的。
要測「沒有這個變數」的測試照樣可以自己 `delenv`。

⚠️ **Windows 的 `Path.home()` 讀的是 `USERPROFILE`、不是 `HOME`**，只換 `HOME` 在這台機器上等於沒換。
⚠️ **紀錄檔不在家目錄底下**（在專案的 `logs\\`），換家目錄蓋不到它，所以另外用共用包的覆寫變數導開。
斷言在 `tests/test_isolation.py`。
"""
from __future__ import annotations

import pytest

import pdf2ppt  # noqa: F401  （先綁好身分：下面幾個變數名是從這支 app 的前綴組出來的）
from winkit import filelog
from winkit import skin as wskin

#: 測試期間一律改指到暫存的家目錄類環境變數。
FAKE_HOME_VARS = ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")


@pytest.fixture(autouse=True)
def _fake_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    for name in FAKE_HOME_VARS:
        d = home / name.lower()
        d.mkdir()
        monkeypatch.setenv(name, str(d))
    # 紀錄檔目錄：導進暫存（不導的話落在專案的 logs\ 底下）
    logs = home / "logs"
    logs.mkdir()
    monkeypatch.setenv(filelog.log_dir_env(), str(logs))
    # 這兩個覆寫若在開發者的環境裡設著，會把落地導回真的位置——清掉，讓它跟著假家目錄走
    monkeypatch.delenv(wskin.skin_cache_env(), raising=False)
    monkeypatch.delenv(filelog.debug_log_env(), raising=False)
    return home
