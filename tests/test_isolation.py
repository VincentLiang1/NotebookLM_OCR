"""測試隔離本身的斷言：「應該沒碰到真的家目錄」要寫成會紅的東西，不能只是「看起來沒事」。

隔離的做法在 `tests/conftest.py`。
"""
from __future__ import annotations

import os
from pathlib import Path

from pdf2ppt import brand
from winkit import filelog, paths
from winkit import skin as wskin


def test_every_home_variable_points_into_the_pytest_temp(tmp_path_factory):
    """四個家目錄類變數都要指在 pytest 的暫存底下；漏一個，那條路徑上的落地就會寫進
    開發者真正的家目錄，而且沒有任何錯誤訊息。

    ⚠️ **名字寫死，不拿 conftest 的那個常數來比**：拿同一個常數比，常數少了一個它也跟著
    少、永遠綠（共同標準「別拿同一個常數算答案」）。"""
    base = tmp_path_factory.getbasetemp().resolve()
    for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(name)
        assert value, f"{name} 沒設：程式會退回平台的預設位置，也就是真的家目錄"
        assert Path(value).resolve().is_relative_to(base), f"{name}={value} 不在 {base} 底下"


def test_everything_this_app_would_write_lands_in_the_temp(tmp_path_factory):
    """直接問程式會把東西放哪——比只看環境變數多驗一層：`Path.home()` 在 Windows 讀的是
    `USERPROFILE`；紀錄檔在專案底下的 `logs\\`，換家目錄根本蓋不到它。"""
    base = tmp_path_factory.getbasetemp().resolve()
    for got in (Path.home(), paths.appdata_root(), wskin.skin_cache_root(), filelog.log_dir()):
        assert Path(got).resolve().is_relative_to(base), f"{got} 不在 {base} 底下"
    assert paths.appdata_root().name == brand.APP_DIR_NAME
