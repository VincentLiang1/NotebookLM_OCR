"""lint 寫成測試（共同標準「型別檢查與 lint 寫成測試的一部分」，2026-12-12 加）。

範圍與第一次開的結果寫在 pyproject.toml 的 [tool.ruff] 上面。只檢查 Windows 一個平台：
本程式只在 Windows 跑，而 ruff 的 F／E9 本來就與平台無關。

⚠️ ruff 不在 dev 群組裡（不動 uv.lock），用 `uv run --no-sync --with` 臨時疊一層帶上，版本釘在
`TOOL`；`--no-sync` 是為了不動本 repo 的 .venv。⚠️ uv 的快取在**真的** LOCALAPPDATA 底下，而
conftest 會把它換成空資料夾——子行程照抄的話每次都重新下載，所以傳收集測試時的環境 `_REAL_ENV`
（只交給 uv 這個外部工具；本程式自己的程式碼照樣只看得到假的家目錄）。
⚠️ 找不到 uv 就讓它紅，不跳過：本機的 skipped 應該是 0（CLAUDE.md「驗證」第 1 步）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: 2026-12-12 第一次開的版本。升版就是這裡改一行；新版多抓到的先當真錯查。
TOOL = "ruff==0.17.7"

_REAL_ENV = dict(os.environ)


def test_ruff_finds_nothing():
    """打錯的名字、沒用到的 import、語法錯。新冒出來的先當真錯查；確定是刻意的（例如
    「載得起來本身就是驗收」的 import），才在那一行加 `# noqa: F401  （理由）`——
    ⚠️ 代碼與全形括號之間要留空白，黏在一起 ruff 認不得那個 noqa。"""
    uv = shutil.which("uv")
    assert uv, "找不到 uv：lint 靠 `uv run --with` 帶工具"
    r = subprocess.run([uv, "run", "--no-sync", "--with", TOOL, "python", "-m", "ruff", "check",
                        "--no-cache", "."],
                       cwd=ROOT, env=_REAL_ENV, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
