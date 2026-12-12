"""突變工具本身的測試(共同標準「工具本身也要有測試」):判定四種結果與還原,壞了的症狀是「報告照印、只是失去意義」。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("nblm_mutate", ROOT / "tools" / "mutate.py")
mutate = importlib.util.module_from_spec(_spec)
sys.modules["nblm_mutate"] = mutate
_spec.loader.exec_module(mutate)

Mutant = mutate.Mutant


def _junit(*cases: tuple[str, str, str]) -> str:
    """(classname, name, 結果 pass|fail|error|skip) → 最小的 junit XML。"""
    body = []
    for cls, name, res in cases:
        inner = {"pass": "", "fail": "<failure/>", "error": "<error/>", "skip": "<skipped/>"}[res]
        body.append(f'<testcase classname="{cls}" name="{name}">{inner}</testcase>')
    return f"<testsuites><testsuite>{''.join(body)}</testsuite></testsuites>"


T = "tests/test_x.py::test_a"


def test_the_real_list_is_clean():
    """真正的清單:撞號、字串漂掉、測試不存在、改了等於沒改,一樣都不准有。"""
    assert mutate.validate(mutate.MUTANTS) == []


def test_validate_catches_each_way_a_list_goes_stale(tmp_path):
    (tmp_path / "m.py").write_text("x = 1\ny = 2\ny = 2\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    ok = "tests/test_m.py::test_ok"
    bad = mutate.validate([
        Mutant("A", "m.py", "x = 1", "x = 2", "", [ok]),
        Mutant("A", "m.py", "x = 1", "x = 3", "", [ok]),            # 撞號
        Mutant("B", "m.py", "gone", "x", "", [ok]),                 # 字串已經不在
        Mutant("C", "m.py", "y = 2", "y = 3", "", [ok]),            # 出現兩次
        Mutant("D", "m.py", "x = 1", "x = 1", "", [ok]),            # 改了等於沒改
        Mutant("E", "m.py", "x = 1", "x = 0", "", ["tests/test_m.py::test_renamed"]),  # 測試改過名
        Mutant("F", "m.py", "x = 1", "x = 0", "", []),              # 沒綁測試
    ], root=tmp_path)
    text = "\n".join(bad)
    for frag in ("A：代號重複", "B：要改的字串", "C：要改的字串", "D：改前改後", "E：綁的測試不存在", "F：沒有綁"):
        assert frag in text, f"沒抓到 {frag}:\n{text}"
    assert not any(p.startswith("A：要改") for p in bad)


@pytest.mark.parametrize("rc, cases, want", [
    (1, [("tests.test_x", "test_a", "fail")], "RED"),
    (1, [("tests.test_x", "test_a", "error")], "RED"),
    (1, [("tests.test_x", "test_a[p1]", "pass"), ("tests.test_x", "test_a[p2]", "fail")], "RED"),
    (0, [("tests.test_x", "test_a", "pass")], "GREEN"),
    (0, [("tests.test_x", "test_a", "skip")], "SKIPPED"),
    (0, [("tests.test_x", "test_other", "pass")], "BROKEN"),   # 綁的那條根本沒跑到
    (4, [], "BROKEN"),                                          # 測試名稱打錯
    (5, [], "BROKEN"),                                          # 一條都沒收到
    (2, [("tests.test_x", "test_a", "fail")], "BROKEN"),        # 收集期出錯:紅不代表抓到
])
def test_the_four_outcomes_are_never_mixed(rc, cases, want):
    """⚠️ BROKEN 算成 RED 是假紅(沒人守看起來有人守),SKIPPED 算成 GREEN 是假洞。只信逐條結果。"""
    got, _ = mutate.classify([T], rc, _junit(*cases))
    assert got == want


def test_a_missing_report_is_broken_not_green():
    assert mutate.classify([T], 0, None)[0] == "BROKEN"


def test_apply_restores_every_byte_even_when_the_run_blows_up(tmp_path):
    """還原寫在 finally、逐位元組:CRLF 不被改成 LF,跑測試時當掉也一樣回來,備份也清掉。"""
    src = tmp_path / "m.py"
    original = b"a = 1\r\nb = 2\r\n"
    src.write_bytes(original)
    seen = {}

    def boom(_tests):
        seen["during"] = src.read_bytes()
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        mutate.apply(Mutant("Z", "m.py", "a = 1\nb = 2", "a = 9\nb = 2", "", [T]),
                     runner=boom, root=tmp_path, backup=tmp_path / "bak")
    assert seen["during"] == b"a = 9\r\nb = 2\r\n", "多行突變沒照原檔的 CRLF 換行,會找不到字串"
    assert src.read_bytes() == original
    assert not list((tmp_path / "bak").rglob("*.py"))


def test_a_backup_left_by_a_killed_run_is_restored_first(tmp_path):
    """被硬殺(SIGKILL、關視窗)時 finally 不會跑;下次啟動要先把備份寫回原檔。"""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.py").write_bytes(b"broken")
    (tmp_path / "bak" / "src").mkdir(parents=True)
    (tmp_path / "bak" / "src" / "m.py").write_bytes(b"original")
    assert mutate.restore_leftovers(root=tmp_path, backup=tmp_path / "bak") == ["src/m.py"]
    assert (tmp_path / "src" / "m.py").read_bytes() == b"original"
    assert not (tmp_path / "bak").exists()
