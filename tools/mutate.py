r"""故障注入（突變測試）：把程式故意改壞一處，確認負責守它的測試真的會變紅，再逐位元組還原。

用法：
    uv run python tools/mutate.py              # 全部跑一輪（約一分鐘）
    uv run python tools/mutate.py M4 M9        # 只跑指定幾條
    uv run python tools/mutate.py --list       # 列出清單，不動任何檔案
    uv run python tools/mutate.py --who M7     # 逃掉時：套著突變跑整套，印出實際是誰變紅

**存在的理由**（2026-12-12 照 wiki-feeder 那份共同標準的「故障注入」一章加）：事後補的測試很容易
變成「把程式現在的行為抄一遍」，而那種測試**永遠是綠的，包括程式壞掉的時候**。一條測試沒被突變
戳過，只代表它「有跑過」，不代表它「會抓到」。

**範圍**（使用者 2026-12-12 選的）：只戳**已經有測試守著**的地方——文件一致性、GUI 小函式、
落地路徑與隔離、啟動器產生器、lint。轉換管線（ocr／style／blocks／builder）沒有單元測試，
它的回歸靠五份 deck 逐行比對（`docs/spec/10-驗收準則與測試策略.md` §10.1），這裡沒有測試可綁。

**結果分四種，一定分開報**：
  RED      抓到了：綁定的測試裡至少一條紅
  GREEN    逃掉了：程式壞了，綁定的測試全綠 → 先 `--who`，再判斷是綁錯、突變沒效，還是真的沒人守
  BROKEN   跑不起來：要改的字串找不到、測試名稱打錯、pytest 自己出錯（exit 2~5）、綁的測試一條都沒跑到
  SKIPPED  這台驗不了：綁的測試全被跳過。本機的 skipped 應該是 0（CLAUDE.md「驗證」第 1 步），
           這一類應該永遠是 0；還是分開數，因為混進 GREEN 就是假洞
⚠️ **判定只信 junit XML 裡逐條的結果**，不信 exit code：pytest 只有 1 是「測試失敗」。

⚠️ **改的是這一份工作樹的原檔**（要驗的正是這一份樹裡的測試抓不抓得到，`docs/dev/verification.md`
§2c 的第二條路）：改檔**之前**先把原文抄進專案底下 `.claude` 裡的備份資料夾，`finally` 逐位元組
寫回並刪掉備份；行程被硬殺（工具逾時、關視窗）時 `finally` 不會跑，下次啟動第一件事就是把備份
寫回原檔。**跑的那一分鐘不要同時開 GUI 或轉檔**——讀到的可能是突變版。
⚠️ 一律 `PYTHONDONTWRITEBYTECODE=1`：等長替換加同一秒還原時，`.pyc` 只看修改時間＋大小，
會讓原始碼正常、執行的卻是突變版。還原後也刪一次該檔的快取。
⚠️ 只改本 repo 的檔，**絕不改共用包**（它被三個下游 editable 指著，那邊的突變在它自己的 repo）。

**新增防線時一併加突變**；挑法是「這一行寫錯或拿掉，使用者會遇到什麼事」，那句話就是 `why`。
代號不重排、不回收：刪掉的條目編號燒掉，新的接在最大號之後。結果紀錄在 `docs/dev/verification.md` §5。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKUP = ROOT / ".claude" / "mutate-backup"

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


@dataclass(frozen=True)
class Mutant:
    tag: str
    path: str            # 相對 ROOT
    old: str             # 原本的程式（逐字，只能出現一次）
    new: str             # 改壞成這樣
    why: str             # 改壞之後，使用者會遇到什麼事
    tests: list[str] = field(default_factory=list)   # 負責守的測試（nodeid，不帶參數）


_GUI = "pdf2ppt_gui_2.py"
_TG = "tests/test_gui_helpers.py::"
_TD = "tests/test_docs.py::"

MUTANTS: list[Mutant] = [
    # ---- cli 與 GUI 之間的約定（數字與字樣是手抄的兩份）----
    Mutant("M1", "pdf2ppt/cli.py", "PARTIAL_RC = 3", "PARTIAL_RC = 5",
           "cli 的「部分頁面降級」結束碼改了而 GUI 那份沒跟 → 有頁面只剩原圖時，GUI 報成整份失敗"
           "（或報成全部成功），使用者不知道哪幾頁要自己補",
           [_TD + "test_the_partial_exit_code_is_the_same_number_in_both_places"]),
    Mutant("M2", "pdf2ppt/cli.py", "CANCELLED_RC = 4", "CANCELLED_RC = 2",
           "按停止之後 GUI 認不得結束碼 → 使用者自己按的停止被報成轉檔失敗",
           [_TD + "test_the_cancelled_exit_code_is_the_same_number_in_both_places"]),
    Mutant("M3", "pdf2ppt/cli.py",
           'head = f"page {idx + 1} ({n}/{len(page_indices)})"',
           'head = f"page {idx + 1} [{n}/{len(page_indices)}]"',
           "cli 每頁那一行的格式改了 → GUI 的進度條與「第幾頁」狀態字從此不動，看起來像當掉",
           [_TD + "test_the_gui_reads_the_words_cli_actually_prints"]),
    Mutant("M4", _GUI, r'_PAGE_RE = re.compile(r"^page \d+ \((\d+)/(\d+)\)")',
           r'_PAGE_RE = re.compile(r"^page (\d+) \((\d+)/\d+\)")',
           "進度取成頁碼而不是序號 → 用 --pages 3-5 時進度條一開始就超過 100%、狀態字報錯頁數",
           [_TG + "test_page_line_is_parsed_from_the_real_cli_format"]),
    Mutant("M5", "pdf2ppt/cli.py",
           '    ap.add_argument("--keep-tiny-text", action="store_true",',
           '    ap.add_argument("--extra-switch", action="store_true")\n'
           '    ap.add_argument("--keep-tiny-text", action="store_true",',
           "新增一個命令列選項卻沒進 README 的選項表、也沒給 GUI 控制項 → 使用者不知道有這個選項",
           [_TD + "test_every_cli_flag_is_in_the_readme_option_table",
            _TD + "test_every_cli_flag_has_a_gui_control"]),
    # ---- GUI 的結果列與路徑顯示 ----
    Mutant("M6", _GUI, "    if not hits:\n        return warning",
           '    if not hits:\n        return "有頁面降級"',
           "認不得的警告被吃掉換成一句籠統的話 → 使用者連「是哪幾頁」都問不到",
           [_TG + "test_an_unrecognised_warning_is_passed_through_untouched"]),
    Mutant("M7", _GUI, "groups.setdefault(how, []).append(page)",
           "groups.setdefault(how + page, []).append(page)",
           "降級頁碼不再按下場合併 → 30 頁降級 12 頁時結果列逐頁列出、長到放不下",
           [_TG + "test_degraded_pages_are_grouped_and_translated"]),
    Mutant("M8", _GUI, r'return f"{text[:head]}…\\{name}" if head else f"…\\{name}"',
           'return text[:budget - 1] + "…"',
           "長路徑從尾巴砍 → 輸出那一行看不到檔名，使用者無從確認會存成哪個檔",
           [_TG + "test_shortening_a_path_never_eats_the_file_name"]),
    # ---- 啟動失敗的握手、單一實例 ----
    Mutant("M9", _GUI,
           "        shown = True          # ⚠️ 這一行要在 destroy() 之前（見 docstring 最後兩段）\n"
           "        root.destroy()",
           "        root.destroy()\n        shown = True",
           "訊息框跳過了、收尾 destroy() 卻炸掉時回報「沒跳」→ 啟動器再跳一次同樣的訊息，使用者看到兩個框",
           [_TG + "test_a_box_that_appeared_is_reported_as_appeared_even_if_teardown_blows_up"]),
    Mutant("M10", _GUI,
           "    if not is_project_dir(PROJECT_DIR):\n"
           "        return SELF_REPORTED_RC if fail_no_project() else 1",
           "    if not is_project_dir(PROJECT_DIR):\n"
           "        return SELF_REPORTED_RC",
           "訊息框根本沒跳出來也回報「已說明過」→ 啟動器把攔到的錯誤連同暫存檔刪掉，使用者什麼都看不到",
           [_TG + "test_a_copy_that_cannot_run_never_takes_the_lock"]),
    Mutant("M11", _GUI, "    if not winui.single_instance_or_raise():\n        return 0",
           "    if not winui.single_instance_or_raise():\n        return 1",
           "已經開著時再點一次回非 0 → 啟動器跳錯誤框，還觸發「5 秒內失敗就用 uv 重跑」，真的開出第二個視窗",
           [_TG + "test_a_second_instance_shows_the_existing_window_instead_of_opening_one"]),
    # ---- 視窗與進度條 ----
    Mutant("M12", _GUI, 'self.progress.config(mode="indeterminate", maximum=SPIN_STEPS, value=0)',
           'self.progress.config(mode="indeterminate", value=0)',
           "第二趟轉檔的進度條沿用上一趟的頁數當動畫週期 → 滑塊四五步就走完全程、左右亂跳",
           [_TG + "test_each_run_resets_the_spinner_period_not_just_the_mode"]),
    Mutant("M13", _GUI, '        winui.set_backdrop(self, self.pal["page"])\n',
           "",
           "視窗沒有底色刷 → 最小化再還原時還沒畫到的地方是黑的",
           [_TG + "test_the_window_still_paints_a_backdrop_and_does_it_after_withdraw"]),
    # ---- 啟動器產生器 ----
    Mutant("M14", "tools/make_launcher.py", "        self_reported_rc=SELF_REPORTED_RC,",
           "        self_reported_rc=1,",
           "啟動器與 GUI 的「我已經自己跳過框」暗號對不上 → 同一件事使用者看到兩個框，或一個都沒有",
           [_TD + "test_the_self_reported_exit_code_matches_the_launcher",
            _TD + "test_the_shipped_launcher_is_what_the_generator_writes_today"]),
    # ---- 文件與程式碼的常數一致（CLAUDE.md 引用的門檻）----
    Mutant("M15", "pdf2ppt/blocks.py", "LATIN_MIN_SCORE = 0.75", "LATIN_MIN_SCORE = 0.70",
           "程式的丟棄門檻改了、CLAUDE.md 還寫舊值 → 下一個人照文件推理，誤以為 0.70~0.75 的亂碼會被丟",
           [_TD + "test_claude_md_constant_values_match_the_code"]),
    Mutant("M16", "pdf2ppt/blocks.py", "CHIP_BG_SPREAD = 25", "CHIP_BG_SPREAD = 40",
           "晶片底色的整組極差門檻漂成配對門檻 40 → 文件說擋得住的假組（極差 39）其實擋不住，沒人知道",
           [_TD + "test_claude_md_constant_values_match_the_code"]),
    Mutant("M17", "pdf2ppt/style.py", "BOLD_R_THRESH = 0.13", "BOLD_R_THRESH = 0.15",
           "粗體模板門檻改了、文件沒跟 → 文件寫「門檻與 σ=1.2 綁定」的那個數字已經不是真的",
           [_TD + "test_claude_md_constant_values_match_the_code"]),
    Mutant("M18", "pdf2ppt/ocr.py", "ROT90_MIN_HW = 1.5", "ROT90_MIN_HW = 2.0",
           "方向分類器閘門的長寬比漂了、文件沒跟 → 下一個人照文件判斷哪些框會被轉 90 度，判錯",
           [_TD + "test_claude_md_constant_values_match_the_code"]),
    # ---- 文件測試本身 ----
    Mutant("M19", "CLAUDE.md", "（38,000 字元上限，測試守著）", "（40,000 字元上限，測試守著）",
           "CLAUDE.md 寫的上限跟測試守的不一樣 → 讀的人以為還有空間，規則悄悄失效",
           ["tests/test_docs_index.py::test_claude_md_states_its_own_cap"]),
    # ---- 2026-12-12 新加的防線（隔離、lint）----
    Mutant("M20", "tests/conftest.py",
           'FAKE_HOME_VARS = ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")',
           'FAKE_HOME_VARS = ("HOME", "LOCALAPPDATA", "APPDATA")',
           "Windows 的 Path.home() 讀 USERPROFILE：漏換它，忘了 setenv 的測試就寫進開發者真的家目錄",
           ["tests/test_isolation.py::test_every_home_variable_points_into_the_pytest_temp",
            "tests/test_isolation.py::test_everything_this_app_would_write_lands_in_the_temp"]),
    Mutant("M21", "tests/conftest.py",
           "    monkeypatch.setenv(filelog.log_dir_env(), str(logs))\n", "",
           "紀錄檔目錄沒導開 → 測試開 App 時把空殼紀錄檔寫進專案的 logs，使用者回報問題時挑錯檔",
           ["tests/test_isolation.py::test_everything_this_app_would_write_lands_in_the_temp"]),
    Mutant("M22", "pdf2ppt/render.py", "import numpy as np\nimport pymupdf",
           "import numpy as np\nimport os\nimport pymupdf",
           "lint 測試沒有真的在跑 ruff → 打錯的名字（像 2026-12-12 抓到的死函式）要等使用者點到才 NameError",
           ["tests/test_lint.py::test_ruff_finds_nothing"]),
]


# ---------------------------------------------------------------- 清單本身的檢查

def _nl(raw: bytes) -> str:
    return "\r\n" if b"\r\n" in raw else "\n"


def _test_exists(nodeid: str, root: Path) -> bool:
    file, _, name = nodeid.partition("::")
    p = root / file
    if not name or not p.is_file():
        return False
    return f"def {name}(" in p.read_text(encoding="utf-8")


def validate(mutants: list[Mutant], root: Path = ROOT) -> list[str]:
    """清單是資料，也會壞；每一種壞法的症狀都是「報告照印，只是失去意義」。"""
    problems: list[str] = []
    seen: set[str] = set()
    for m in mutants:
        if m.tag in seen:
            problems.append(f"{m.tag}：代號重複")
        seen.add(m.tag)
        if m.old == m.new:
            problems.append(f"{m.tag}：改前改後一模一樣")
        p = root / m.path
        if not p.is_file():
            problems.append(f"{m.tag}：檔案不存在 {m.path}")
            continue
        raw = p.read_bytes()
        text = raw.decode("utf-8")
        n = text.count(m.old.replace("\n", _nl(raw)))
        if n != 1:
            problems.append(f"{m.tag}：要改的字串在 {m.path} 出現 {n} 次（必須剛好 1 次）")
        if not m.tests:
            problems.append(f"{m.tag}：沒有綁任何測試")
        for t in m.tests:
            if not _test_exists(t, root):
                problems.append(f"{m.tag}：綁的測試不存在 {t}")
    return problems


# ---------------------------------------------------------------- 判定

def classify(requested: list[str], rc: int, junit_xml: str | None) -> tuple[str, str]:
    """只看 junit XML 逐條的結果。回 (RED|GREEN|BROKEN|SKIPPED, 說明)。"""
    if rc not in (0, 1) or not junit_xml:
        return "BROKEN", f"pytest exit {rc}（只有 0/1 是測試本身的結果）"
    got: dict[str, list[str]] = {t: [] for t in requested}
    for c in ET.fromstring(junit_xml).iter("testcase"):
        base = c.get("name", "").split("[", 1)[0]
        nodeid = c.get("classname", "").replace(".", "/") + ".py::" + base
        if nodeid not in got:
            continue
        if c.find("failure") is not None or c.find("error") is not None:
            got[nodeid].append("fail")
        elif c.find("skipped") is not None:
            got[nodeid].append("skip")
        else:
            got[nodeid].append("pass")
    unrun = [t for t, r in got.items() if not r]
    if unrun:
        return "BROKEN", f"綁的測試沒跑到：{unrun}"
    flat = [r for rs in got.values() for r in rs]
    if "fail" in flat:
        return "RED", f"紅：{[t for t, rs in got.items() if 'fail' in rs]}"
    if all(r == "skip" for r in flat):
        return "SKIPPED", "綁的測試在這台全被跳過"
    return "GREEN", "綁的測試全綠"


def _pytest(args: list[str], xml: Path) -> subprocess.CompletedProcess:
    # ⚠️ PYTHONIOENCODING：子行程沒有主控台時 stdout 走 cp950，這裡用 utf-8 讀會在讀取執行緒
    # 炸 UnicodeDecodeError（2026-12-12 第一輪實際噴了一整頁；判定只看 junit，所以結果沒錯，但雜訊蓋掉報告）
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           f"--junitxml={xml}", *args],
                          cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")


def run_tests(nodeids: list[str]) -> tuple[str, str]:
    with tempfile.TemporaryDirectory() as d:
        xml = Path(d) / "junit.xml"
        r = _pytest(nodeids, xml)
        text = xml.read_text(encoding="utf-8") if xml.exists() else None
    return classify(nodeids, r.returncode, text)


# ---------------------------------------------------------------- 改壞與還原

def _drop_bytecode(path: Path) -> None:
    cache = path.parent / "__pycache__"
    if cache.is_dir():
        for pyc in cache.glob(f"{path.stem}.*.pyc"):
            pyc.unlink(missing_ok=True)


def restore_leftovers(root: Path = ROOT, backup: Path = BACKUP) -> list[str]:
    """上一次被硬殺時留下的備份：先寫回原檔再開始。回傳還原了哪些檔。"""
    done = []
    if backup.is_dir():
        for b in sorted(p for p in backup.rglob("*") if p.is_file()):
            rel = b.relative_to(backup)
            (root / rel).write_bytes(b.read_bytes())
            done.append(rel.as_posix())
        shutil.rmtree(backup)
    return done


def apply(m: Mutant, runner=run_tests, root: Path = ROOT, backup: Path = BACKUP) -> tuple[str, str]:
    path = root / m.path
    original = path.read_bytes()                       # 逐位元組讀：保留 CRLF
    nl = _nl(original)
    text = original.decode("utf-8")
    saved = backup / m.path
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(original)                        # 先落地，再改（硬殺也救得回來）
    try:
        path.write_bytes(text.replace(m.old.replace("\n", nl), m.new.replace("\n", nl), 1)
                         .encode("utf-8"))
        return runner(m.tests)
    finally:
        path.write_bytes(original)                     # 一定還原，逐位元組，不靠 git
        _drop_bytecode(path)
        saved.unlink(missing_ok=True)
        if not any(f.is_file() for f in backup.rglob("*")):
            shutil.rmtree(backup, ignore_errors=True)     # 空的備份資料夾不留（留著像是有東西沒還原）


def who(m: Mutant) -> list[str]:
    """套著突變跑整套，回傳實際紅掉的測試（綁錯測試時用）。"""
    reds: list[str] = []

    def full(_tests):
        with tempfile.TemporaryDirectory() as d:
            xml = Path(d) / "junit.xml"
            _pytest([], xml)
            if xml.exists():
                for c in ET.fromstring(xml.read_text(encoding="utf-8")).iter("testcase"):
                    if c.find("failure") is not None or c.find("error") is not None:
                        reds.append(c.get("classname", "").replace(".", "/") + ".py::"
                                    + c.get("name", ""))
        return "WHO", ""

    apply(m, runner=full)
    return reds


# ---------------------------------------------------------------- 入口

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("tags", nargs="*")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--who", metavar="TAG")
    a = ap.parse_args(argv)

    for rel in restore_leftovers():
        print(f"⚠ 上一次沒還原完，已先寫回：{rel}")

    if problems := validate(MUTANTS):
        print("突變清單本身有問題，先修清單：", *problems, sep="\n  ")
        return 2
    by_tag = {m.tag: m for m in MUTANTS}

    if a.list:
        for m in MUTANTS:
            print(f"{m.tag:<4} {m.path:<24} {m.why}")
        return 0
    if a.who:
        if a.who not in by_tag:
            print(f"沒有 {a.who}")
            return 2
        reds = who(by_tag[a.who])
        print(f"{a.who} 套上之後整套紅掉的：",
              *(reds or ["（沒有：整套全綠——突變沒效，或真的沒人守）"]), sep="\n  ")
        return 0

    unknown = [t for t in a.tags if t not in by_tag]
    if unknown:
        print(f"沒有這些代號：{unknown}")
        return 2
    chosen = [by_tag[t] for t in a.tags] if a.tags else MUTANTS

    bound = sorted({t for m in chosen for t in m.tests})
    base, detail = run_tests(bound)
    if base != "GREEN":
        print(f"基準不是綠的（{base}：{detail}），每一條都會變成假 RED，停。")
        return 2

    counts = {"RED": 0, "GREEN": 0, "BROKEN": 0, "SKIPPED": 0}
    for m in chosen:
        res, detail = apply(m)
        counts[res] += 1
        print(f"{m.tag:<4} {res:<7} {m.why}")
        if res != "RED":
            print(f"       └ {detail}")
    print("\n" + "  ".join(f"{k} {v}" for k, v in counts.items()), f"（共 {len(chosen)} 條）")
    return 0 if counts["GREEN"] == counts["BROKEN"] == counts["SKIPPED"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
