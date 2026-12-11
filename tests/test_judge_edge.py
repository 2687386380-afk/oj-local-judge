# -*- coding: utf-8 -*-
r"""ojlib.py / judge.py / duipai.py 的 Windows 边界情况测试（只测不改）。

约定：
  * 所有源文件、测例、编译产物都放在临时目录里；仓库里的 problems/、web/、contests/
    以及任何已有 .py 都不会被改动。judge / duipai 通过 mock.patch 把
    PROBLEMS_DIR / BUILD_DIR / OUT_DIR 指到临时目录。
  * 被测程序都是自造的极小 C++ 程序（回显 token、死循环、崩溃、大输出等），
    不包含任何题目的参考解法。
  * 发现的缺陷只记录在 tests/BUGS.md，本文件不做任何修复。

运行：
    C:\msys64\ucrt64\bin\python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import ctypes
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import duipai  # noqa: E402
import judge  # noqa: E402
import ojlib  # noqa: E402

# --------------------------------------------------------------------------
# 被测用的极小 C++ 程序（全部与具体题目无关，只用来探测评测器行为）
# --------------------------------------------------------------------------

DUMP_PID = r"""
#include <cstdio>
#include <cstdlib>
#include <process.h>
static void dump_pid(const char* suffix) {
    const char* base = getenv("OJ_EDGE_PIDFILE");
    if (!base) return;
    char path[4096];
    snprintf(path, sizeof path, "%s%s", base, suffix);
    FILE* f = fopen(path, "w");
    if (f) { fprintf(f, "%lu\n", (unsigned long)_getpid()); fclose(f); }
}
"""

# 回显所有整数 token，每个一行，方便比对输入归一化是否正确
CPP_ECHO_TOKENS = r"""
#include <cstdio>
int main() {
    long long v;
    while (scanf("%lld", &v) == 1) printf("[%lld]\n", v);
    return 0;
}
"""

# 按行回显，用来验证 CRLF / CR 换行的输入是否被正确归一化
CPP_ECHO_LINES = r"""
#include <cstdio>
#include <string>
#include <iostream>
int main() {
    std::string line;
    while (std::getline(std::cin, line)) printf("[%s]\n", line.c_str());
    return 0;
}
"""

# 与 CPP_ECHO_TOKENS 输出不同，用于对拍「发现不一致」
CPP_ECHO_TOKENS_ALT = r"""
#include <cstdio>
int main() {
    long long v;
    while (scanf("%lld", &v) == 1) printf("<%lld>\n", v);
    return 0;
}
"""

CPP_PID_LOOP = DUMP_PID + r"""
#include <process.h>
int main() {
    dump_pid("");
    volatile unsigned long long x = 0;
    while (1) { x += 1; }
    return 0;
}
"""

# 自己再拉起一个同样死循环的子进程，用来检查超时后进程树是否被清干净
CPP_SPAWN_LOOP = DUMP_PID + r"""
#include <process.h>
int main(int argc, char** argv) {
    if (argc > 1) {
        dump_pid(".child");
        volatile unsigned long long x = 0;
        while (1) { x += 1; }
        return 0;
    }
    dump_pid(".parent");
    _spawnl(_P_NOWAIT, argv[0], argv[0], "child", (char*)0);
    volatile unsigned long long x = 0;
    while (1) { x += 1; }
    return 0;
}
"""

BIG_LINES = 104000          # 每行 100 字符 + 换行 = 101 字节
BIG_WIDTH = 100
BIG_BYTES = BIG_LINES * (BIG_WIDTH + 1)   # 10_504_000 ≈ 10MB

CPP_BIG_STDOUT = r"""
#include <cstdio>
#include <io.h>
#include <fcntl.h>
int main() {
    _setmode(_fileno(stdout), _O_BINARY);
    static char line[101];
    for (int i = 0; i < 100; ++i) line[i] = (char)('0' + (i % 10));
    line[100] = '\n';
    for (int i = 0; i < 104000; ++i) fwrite(line, 1, 101, stdout);
    return 0;
}
"""

CPP_BIG_STDERR = r"""
#include <cstdio>
#include <io.h>
#include <fcntl.h>
int main() {
    _setmode(_fileno(stderr), _O_BINARY);
    static char line[101];
    for (int i = 0; i < 100; ++i) line[i] = (char)('0' + (i % 10));
    line[100] = '\n';
    for (int i = 0; i < 104000; ++i) fwrite(line, 1, 101, stderr);
    return 0;
}
"""

CPP_BIG_THEN_LOOP = r"""
#include <cstdio>
#include <io.h>
#include <fcntl.h>
int main() {
    _setmode(_fileno(stdout), _O_BINARY);
    static char line[101];
    for (int i = 0; i < 100; ++i) line[i] = (char)('0' + (i % 10));
    line[100] = '\n';
    for (int i = 0; i < 104000; ++i) fwrite(line, 1, 101, stdout);
    fflush(stdout);
    volatile unsigned long long x = 0;
    while (1) { x += 1; }
    return 0;
}
"""

CPP_IGNORES_STDIN = r"""
#include <cstdio>
int main() { printf("done\n"); return 0; }
"""

CPP_DIV_ZERO = r"""
#include <cstdio>
int main() {
    volatile int a = 10, b = 0;
    printf("%d\n", a / b);
    return 0;
}
"""

CPP_STACK_OVERFLOW = r"""
#include <cstdio>
__attribute__((noinline)) int deep(int n) {
    volatile char buf[2048];
    buf[0] = (char)n;
    if (n > 0) return deep(n - 1) + buf[0];
    return 0;
}
int main() { printf("%d\n", deep(100000000)); return 0; }
"""

# 假编译器：模仿 g++ 驱动 + cc1plus 的父子结构，用来确定性地检查编译超时
CPP_FAKE_GPP = DUMP_PID + r"""
#include <process.h>
#include <string>
#include <windows.h>
int main(int argc, char** argv) {
    if (argc > 1 && std::string(argv[1]) == "cc1") {
        dump_pid(".cc1");
        Sleep(20000);
        return 0;
    }
    dump_pid(".driver");
    _spawnl(_P_NOWAIT, argv[0], argv[0], "cc1", (char*)0);
    Sleep(20000);
    return 0;
}
"""

GEN_PY = "print('1 2')\nprint('3 4')\n"

SLOW_SOURCE_STATEMENTS = 400000


def slow_source(statements=SLOW_SOURCE_STATEMENTS):
    """生成一份编译很慢（但能编译通过）的源文件。"""
    body = "".join("    acc += %d;\n" % (i % 97) for i in range(statements))
    return ('#include <cstdio>\nint main() {\n    long long acc = 0;\n'
            + body + '    printf("%lld\\n", acc);\n    return 0;\n}\n')


# --------------------------------------------------------------------------
# Windows 进程工具
# --------------------------------------------------------------------------

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_TERMINATE = 0x0001
_STILL_ACTIVE = 259


def pid_alive(pid):
    """进程还在跑（未退出）返回 True。"""
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    code = wintypes.DWORD()
    ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel.CloseHandle(handle)
    if not ok:
        return False
    return code.value == _STILL_ACTIVE


def kill_pid(pid):
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(_PROCESS_TERMINATE, False, int(pid))
    if not handle:
        return False
    ok = kernel.TerminateProcess(handle, 1)
    kernel.CloseHandle(handle)
    return bool(ok)


def tasklist_pids(image_name):
    """用 tasklist 查某个映像名当前有哪些进程，返回 PID 集合。"""
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq " + image_name, "/FO", "CSV", "/NH"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
        )
    except Exception:
        return set()
    pids = set()
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line or line.startswith("INFO:"):
            continue
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2:
            try:
                pids.add(int(parts[1]))
            except ValueError:
                pass
    return pids


class ProcessWatcher(threading.Thread):
    """后台轮询某个映像名的进程数量，用来抓「超时之后还在跑」的编译器进程。"""

    def __init__(self, image_name, interval=0.1):
        super().__init__(daemon=True)
        self.image_name = image_name
        self.interval = interval
        self.samples = []            # [(相对秒数, 进程数)]
        self.started = time.perf_counter()
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            self.samples.append((time.perf_counter() - self.started,
                                 len(tasklist_pids(self.image_name))))
            self._stop.wait(self.interval)

    def stop(self):
        self._stop.set()
        self.join(timeout=15)

    def after(self, seconds):
        return [(t, n) for t, n in self.samples if t > seconds and n > 0]


# --------------------------------------------------------------------------
# 模块级工作区：所有编译产物都放这里，进程退出前清掉
# --------------------------------------------------------------------------

WORKSHOP = None
_PROGRAMS = {}
_TRACKED_PIDS = set()


def setUpModule():
    global WORKSHOP
    if os.name != "nt":
        raise unittest.SkipTest("本文件只针对 Windows")
    try:
        ojlib.resolve_tool(ojlib.load_config(), "gpp")
    except ojlib.JudgeError as exc:
        raise unittest.SkipTest("没有可用的 g++：%s" % exc)
    WORKSHOP = Path(tempfile.mkdtemp(prefix="oj-edge-"))
    (WORKSHOP / "programs").mkdir(parents=True, exist_ok=True)


def tearDownModule():
    for pid in list(_TRACKED_PIDS):
        if pid_alive(pid):
            kill_pid(pid)
    _TRACKED_PIDS.clear()
    if WORKSHOP is not None:
        shutil.rmtree(WORKSHOP, ignore_errors=True)


def build_program(name, source):
    """编译一次并缓存，返回 exe 路径。"""
    if name in _PROGRAMS:
        return _PROGRAMS[name]
    src = WORKSHOP / "programs" / (name + ".cpp")
    src.write_text(source, encoding="utf-8")
    exe = WORKSHOP / "programs" / (name + ".exe")
    comp = ojlib.compile_cpp(src, exe, ojlib.load_config())
    if not comp["ok"]:
        raise AssertionError("测试用程序 %s 编译失败：\n%s" % (name, comp["output"]))
    _PROGRAMS[name] = exe
    return exe


def read_pid(path):
    text = Path(path).read_text(encoding="utf-8").strip()
    return int(text)


class EdgeTestCase(unittest.TestCase):
    """公共脚手架：每个用例一个临时目录，结束后清理残留进程与崩溃报告弹窗。"""

    def setUp(self):
        self.cfg = ojlib.load_config()
        self.tmpdir = WORKSHOP / ("%s-%s" % (type(self).__name__, self._testMethodName))
        self.tmpdir.mkdir(parents=True, exist_ok=True)
        self._wer_before = tasklist_pids("WerFault.exe")
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for pid in list(_TRACKED_PIDS):
            if pid_alive(pid):
                kill_pid(pid)
            _TRACKED_PIDS.discard(pid)
        # 被测程序崩溃时 Windows 会拉起 WerFault.exe，它会继承管道句柄并弹窗；
        # 这里只清掉本用例运行期间新出现的那些。
        for pid in tasklist_pids("WerFault.exe") - self._wer_before:
            kill_pid(pid)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # ---- 工具 ----

    def track(self, pid):
        _TRACKED_PIDS.add(int(pid))
        return int(pid)

    def new_path(self, name):
        return self.tmpdir / name

    def write_cpp(self, name, source):
        path = self.tmpdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return path

    def make_problem(self, problem_id, cases):
        """在临时目录里造一道题：cases = [(输入字节, 期望输出字节), ...]"""
        root = self.tmpdir / "problems"
        pdir = root / problem_id
        (pdir / "tests").mkdir(parents=True, exist_ok=True)
        for index, (data, expected) in enumerate(cases, 1):
            (pdir / "tests" / ("%d.in" % index)).write_bytes(data)
            (pdir / "tests" / ("%d.out" % index)).write_bytes(expected)
        return pdir

    def run_judge(self, problem_id, cpp_path, time_limit):
        with mock.patch.object(ojlib, "PROBLEMS_DIR", self.tmpdir / "problems"), \
                mock.patch.object(ojlib, "BUILD_DIR", self.tmpdir / "build"):
            return judge.judge(problem_id, cpp_path, time_limit=time_limit, cfg=self.cfg)

    def run_duipai(self, my_cpp, brute_cpp, gen_py, count=2, tl=5.0):
        out_dir = self.tmpdir / "duipai_out"
        buf = io.StringIO()
        with mock.patch.object(ojlib, "BUILD_DIR", self.tmpdir / "build"), \
                mock.patch.object(duipai, "OUT_DIR", out_dir), \
                contextlib.redirect_stdout(buf):
            code = duipai.main([str(my_cpp), str(brute_cpp), str(gen_py), str(count),
                                "--tl", str(tl), "--quiet"])
        return code, out_dir, buf.getvalue()


# --------------------------------------------------------------------------
# 1. 超时后子进程是否真的被杀掉
# --------------------------------------------------------------------------

class TimeoutKillTests(EdgeTestCase):

    def test_tle_kills_the_child_process(self):
        exe = build_program("pid_loop", CPP_PID_LOOP)
        pidfile = self.new_path("child.pid")
        with mock.patch.dict(os.environ, {"OJ_EDGE_PIDFILE": str(pidfile)}):
            run = ojlib.run_program(exe, b"", 1.0)
        self.assertEqual(run["status"], "TLE")
        self.assertTrue(pidfile.exists(), "被测程序没写出自己的 PID，无法验证是否被杀")
        pid = self.track(read_pid(pidfile))
        self.assertFalse(pid_alive(pid), "超时后子进程 %d 仍然存活，没有被杀掉" % pid)

    def test_tle_kills_the_whole_process_tree(self):
        exe = build_program("spawn_loop", CPP_SPAWN_LOOP)
        pidfile = self.new_path("tree.pid")
        with mock.patch.dict(os.environ, {"OJ_EDGE_PIDFILE": str(pidfile)}):
            started = time.perf_counter()
            run = ojlib.run_program(exe, b"", 1.0)
            elapsed = time.perf_counter() - started

        self.assertEqual(run["status"], "TLE")
        parent_file = Path(str(pidfile) + ".parent")
        child_file = Path(str(pidfile) + ".child")
        self.assertTrue(parent_file.exists(), "父进程没写出 PID")
        self.assertTrue(child_file.exists(), "被测程序没有成功拉起子进程，无法验证进程树")
        parent = self.track(read_pid(parent_file))
        child = self.track(read_pid(child_file))
        self.assertFalse(pid_alive(parent), "超时后子进程 %d 仍然存活" % parent)
        self.assertFalse(
            pid_alive(child),
            "超时后孙进程 %d 仍然存活：run_program 只杀了直接子进程，进程树没有清干净" % child)
        self.assertLess(
            elapsed, 1.0 + 2.0,
            "超时 1.0s，但 run_program 用了 %.2fs 才返回：残留进程一直占着 stdout/stderr 管道"
            % elapsed)


# --------------------------------------------------------------------------
# 2. 输出很大（10MB）时会不会卡死
# --------------------------------------------------------------------------

class LargeOutputTests(EdgeTestCase):

    def test_10mb_stdout_does_not_deadlock(self):
        exe = build_program("big_stdout", CPP_BIG_STDOUT)
        started = time.perf_counter()
        run = ojlib.run_program(exe, b"", 30.0)
        elapsed = time.perf_counter() - started
        self.assertEqual(run["status"], "OK")
        self.assertEqual(run["returncode"], 0)
        self.assertEqual(len(run["stdout"]), BIG_BYTES,
                         "10MB 输出没有完整收回来")
        self.assertGreaterEqual(len(run["stdout"]), 10 * 1024 * 1024)
        self.assertLess(elapsed, 30.0, "读取 10MB 输出用了 %.2fs，疑似卡死" % elapsed)

    def test_10mb_stderr_does_not_deadlock(self):
        exe = build_program("big_stderr", CPP_BIG_STDERR)
        run = ojlib.run_program(exe, b"", 30.0)
        self.assertEqual(run["status"], "OK")
        self.assertEqual(run["returncode"], 0)
        self.assertEqual(len(run["stderr"]), BIG_BYTES)

    def test_10mb_output_then_timeout_still_returns(self):
        exe = build_program("big_then_loop", CPP_BIG_THEN_LOOP)
        started = time.perf_counter()
        run = ojlib.run_program(exe, b"", 2.0)
        elapsed = time.perf_counter() - started
        self.assertEqual(run["status"], "TLE")
        self.assertEqual(len(run["stdout"]), BIG_BYTES, "超时前写出的 10MB 输出丢失了")
        self.assertLess(elapsed, 2.0 + 3.0, "大输出 + 超时用了 %.2fs，疑似卡死" % elapsed)

    def test_10mb_input_to_program_that_ignores_stdin(self):
        exe = build_program("ignores_stdin", CPP_IGNORES_STDIN)
        payload = (b"1234567890" * 1024 + b"\n") * 1100
        self.assertGreaterEqual(len(payload), 10 * 1024 * 1024)
        started = time.perf_counter()
        run = ojlib.run_program(exe, payload, 10.0)
        elapsed = time.perf_counter() - started
        self.assertEqual(run["status"], "OK")
        self.assertEqual(run["returncode"], 0)
        self.assertLess(elapsed, 10.0, "喂 10MB 输入用了 %.2fs，疑似卡死" % elapsed)

    def test_missing_executable_reports_error(self):
        run = ojlib.run_program(self.new_path("不存在的程序.exe"), b"", 2.0)
        self.assertEqual(run["status"], "ERROR")
        self.assertIsNone(run["returncode"])


# --------------------------------------------------------------------------
# 3. 栈溢出 / 除零是否判为 RE
# --------------------------------------------------------------------------

class RuntimeErrorVerdictTests(EdgeTestCase):

    def _judge_crash(self, name, source, time_limit):
        cpp = self.write_cpp(name + ".cpp", source)
        self.make_problem("CRASH", [(b"1 2\n", b"[1]\n[2]\n")])
        return self.run_judge("CRASH", cpp, time_limit)

    def test_divide_by_zero_is_re(self):
        res = self._judge_crash("div_zero", CPP_DIV_ZERO, 1.0)
        record = res["tests"][0]
        self.assertEqual(
            record["verdict"], "RE",
            "除零被判成 %s（耗时 %.2fs）；期望 RE" % (record["verdict"], record["seconds"]))

    def test_stack_overflow_is_re(self):
        res = self._judge_crash("stack_overflow", CPP_STACK_OVERFLOW, 1.0)
        record = res["tests"][0]
        self.assertEqual(
            record["verdict"], "RE",
            "栈溢出被判成 %s（耗时 %.2fs）；期望 RE" % (record["verdict"], record["seconds"]))

    def test_divide_by_zero_is_re_with_long_time_limit(self):
        """对照：时限足够长时崩溃码能拿到，说明问题出在时限与管道等待的竞争上。"""
        res = self._judge_crash("div_zero_long", CPP_DIV_ZERO, 30.0)
        record = res["tests"][0]
        self.assertEqual(record["verdict"], "RE")
        self.assertNotEqual(record.get("returncode"), 0)

    def test_stack_overflow_is_re_with_long_time_limit(self):
        res = self._judge_crash("stack_overflow_long", CPP_STACK_OVERFLOW, 30.0)
        record = res["tests"][0]
        self.assertEqual(record["verdict"], "RE")
        self.assertNotEqual(record.get("returncode"), 0)


# --------------------------------------------------------------------------
# 4. 输入 CRLF / 行尾空格 / 末尾空行时的比较结果
# --------------------------------------------------------------------------

class InputOutputCompareTests(EdgeTestCase):

    def _judge(self, cases, source=CPP_ECHO_TOKENS, time_limit=5.0):
        cpp = self.write_cpp("echo_tokens.cpp", source)
        self.make_problem("CMP", cases)
        return self.run_judge("CMP", cpp, time_limit)

    def test_crlf_input_with_trailing_spaces_and_blank_lines(self):
        res = self._judge([(
            b"1 2\r\n3 4\r\n",
            b"[1]\r\n[2]\r\n[3]\r\n[4]   \r\n\r\n\r\n",
        )])
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_input_with_trailing_spaces_and_tabs(self):
        res = self._judge([(b"1 2   \n3 4\t\n", b"[1]\n[2]\n[3]\n[4]\n")])
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_input_without_trailing_newline(self):
        res = self._judge([(b"1 2\n3 4", b"[1]\n[2]\n[3]\n[4]\n")])
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_input_with_extra_trailing_blank_lines(self):
        res = self._judge([(b"1 2\n3 4\n\n\n", b"[1]\n[2]\n[3]\n[4]\n")])
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_expected_output_with_trailing_blank_lines(self):
        res = self._judge([(b"1 2\n", b"[1]\n[2]\n\n\n")])
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_program_output_crlf_matches_lf_expected(self):
        # 程序用 printf 文本模式输出，Windows 下会变成 CRLF；期望文件是 LF
        res = self._judge([(b"1 2\n", b"[1]\n[2]\n")])
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_leading_spaces_in_expected_still_wa(self):
        res = self._judge([(b"1 2\n", b" [1]\n[2]\n")])
        self.assertEqual(res["verdict"], "WA")
        self.assertEqual(res["tests"][0]["expected"], " [1]")

    def test_blank_line_in_the_middle_still_wa(self):
        res = self._judge([(b"1 2\n", b"[1]\n\n[2]\n")])
        self.assertEqual(res["verdict"], "WA")

    def test_crlf_input_read_by_getline(self):
        res = self._judge([(b"abc\r\ndef\r\n", b"[abc]\n[def]\n")],
                          source=CPP_ECHO_LINES)
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_cr_only_input_read_by_getline(self):
        res = self._judge([(b"abc\rdef\r", b"[abc]\n[def]\n")],
                          source=CPP_ECHO_LINES)
        self.assertEqual(
            res["verdict"], "AC",
            "CR-only 换行的输入没有被归一化：%r" % (res["tests"],))

    def test_normalize_input_bytes(self):
        self.assertEqual(ojlib.normalize_input_bytes(b"1 2\r\n3 4\r\n"), b"1 2\n3 4\n")
        self.assertEqual(ojlib.normalize_input_bytes(b"1 2\n3 4\n"), b"1 2\n3 4\n")

    def test_normalize_output_rules(self):
        self.assertEqual(ojlib.normalize_output("a  \nb\t\n\n\n"), ["a", "b"])
        self.assertEqual(ojlib.normalize_output("a\r\nb\r"), ["a", "b"])
        self.assertEqual(ojlib.normalize_output("a\n\nb\n"), ["a", "", "b"])
        self.assertEqual(ojlib.normalize_output("  a\n"), ["  a"])

    def test_first_diff(self):
        self.assertIsNone(ojlib.first_diff(["a", "b"], ["a", "b"]))
        self.assertEqual(ojlib.first_diff(["a", "b"], ["a", "c"]), (2, "b", "c"))
        self.assertEqual(ojlib.first_diff(["a"], ["a", "b"]), (2, None, "b"))


# --------------------------------------------------------------------------
# 5. 路径里有中文和空格
# --------------------------------------------------------------------------

class ChineseAndSpacePathTests(EdgeTestCase):

    def test_compile_and_run_in_chinese_path_with_spaces(self):
        work = self.tmpdir / "中文 目录 with space"
        work.mkdir(parents=True, exist_ok=True)
        src = work / "源 码.cpp"
        src.write_text(CPP_ECHO_TOKENS, encoding="utf-8")
        exe = work / "程 序.exe"
        comp = ojlib.compile_cpp(src, exe, self.cfg)
        self.assertTrue(comp["ok"], "中文/空格路径下编译失败：\n%s" % comp["output"])
        run = ojlib.run_program(exe, b"1 2\n", 5.0)
        self.assertEqual(run["status"], "OK")
        self.assertEqual(ojlib.normalize_output(ojlib.decode(run["stdout"])), ["[1]", "[2]"])

    def test_judge_with_chinese_and_space_paths(self):
        problems = self.tmpdir / "题库 目录"
        pdir = problems / "P1"
        (pdir / "tests").mkdir(parents=True, exist_ok=True)
        (pdir / "tests" / "1.in").write_bytes(b"1 2\n")
        (pdir / "tests" / "1.out").write_bytes(b"[1]\n[2]\n")
        cpp = self.tmpdir / "提交 目录" / "我的 程序.cpp"
        cpp.parent.mkdir(parents=True, exist_ok=True)
        cpp.write_text(CPP_ECHO_TOKENS, encoding="utf-8")
        with mock.patch.object(ojlib, "PROBLEMS_DIR", problems), \
                mock.patch.object(ojlib, "BUILD_DIR", self.tmpdir / "编译 目录"):
            res = judge.judge("P1", cpp, time_limit=5.0, cfg=self.cfg)
        self.assertEqual(res["verdict"], "AC", res["tests"])

    def test_duipai_with_chinese_and_space_paths(self):
        work = self.tmpdir / "对拍 目录"
        work.mkdir(parents=True, exist_ok=True)
        my_cpp = work / "我的 程序.cpp"
        my_cpp.write_text(CPP_ECHO_TOKENS, encoding="utf-8")
        brute_cpp = work / "暴力 程序.cpp"
        brute_cpp.write_text(CPP_ECHO_TOKENS, encoding="utf-8")
        gen = work / "数据 生成.py"
        gen.write_text(GEN_PY, encoding="utf-8")
        code, out_dir, log = self.run_duipai(my_cpp, brute_cpp, gen, count=2)
        self.assertEqual(code, 0, log)

    def test_chinese_problem_id_is_rejected(self):
        with self.assertRaises(ojlib.JudgeError):
            ojlib.problem_dir("中文题号")


# --------------------------------------------------------------------------
# 6. 编译超时的处理
# --------------------------------------------------------------------------

class CompileTimeoutTests(EdgeTestCase):

    def test_compile_timeout_stops_the_compiler_process_tree(self):
        fake_gpp = build_program("fake_gpp", CPP_FAKE_GPP)
        pidfile = self.new_path("cc.pid")
        dummy_cpp = self.write_cpp("dummy.cpp", "int main() { return 0; }\n")
        dummy_exe = self.new_path("dummy.exe")
        cfg = dict(self.cfg)
        cfg["compile_time_limit"] = 1.0

        with mock.patch.dict(os.environ, {"OJ_EDGE_PIDFILE": str(pidfile)}), \
                mock.patch.object(ojlib, "resolve_tool", return_value=str(fake_gpp)):
            started = time.perf_counter()
            comp = ojlib.compile_cpp(dummy_cpp, dummy_exe, cfg)
            elapsed = time.perf_counter() - started

        self.assertFalse(comp["ok"])
        self.assertIn("编译超时", comp["output"])
        self.assertFalse(dummy_exe.exists(), "编译超时却留下了可执行文件")

        driver_file = Path(str(pidfile) + ".driver")
        cc1_file = Path(str(pidfile) + ".cc1")
        self.assertTrue(driver_file.exists(), "假编译器没有写出 PID")
        self.assertTrue(cc1_file.exists(), "假编译器没有拉起子进程，无法验证进程树")
        driver = self.track(read_pid(driver_file))
        cc1 = self.track(read_pid(cc1_file))
        self.assertFalse(pid_alive(driver), "编译超时后编译器进程 %d 仍然存活" % driver)
        self.assertFalse(pid_alive(cc1),
                         "编译超时后编译器的子进程 %d 仍然存活" % cc1)
        self.assertLess(
            elapsed, 1.0 + 2.0,
            "编译限时 1.0s，但 compile_cpp 用了 %.2fs 才返回："
            "超时后仍在等残留的编译子进程关掉管道" % elapsed)

    def test_compile_timeout_with_real_gpp_leaves_no_cc1plus(self):
        src = self.write_cpp("slow.cpp", slow_source())
        full = ojlib.compile_cpp(src, self.new_path("slow_full.exe"), self.cfg)
        self.assertTrue(full["ok"], full["output"][:500])
        if full["seconds"] < 1.0:
            self.skipTest("这台机器编译这份源码只要 %.2fs，构造不出超时的场景" % full["seconds"])

        cfg = dict(self.cfg)
        cfg["compile_time_limit"] = 0.3
        watcher = ProcessWatcher("cc1plus.exe", interval=0.1)
        watcher.start()
        try:
            comp = ojlib.compile_cpp(src, self.new_path("slow_tl.exe"), cfg)
        finally:
            watcher.stop()

        self.assertFalse(comp["ok"])
        self.assertIn("编译超时", comp["output"])
        self.assertFalse(self.new_path("slow_tl.exe").exists())

        late = watcher.after(0.3 + 0.2)
        self.assertEqual(
            late, [],
            "编译限时 0.3s，但超时后 cc1plus 仍在运行（采样：%r）" % late[:5])
        self.assertLess(
            comp["seconds"], full["seconds"] * 0.6,
            "编译限时 0.3s，实际用了 %.2fs（完整编译 %.2fs）：超时没有真正打断编译"
            % (comp["seconds"], full["seconds"]))


# --------------------------------------------------------------------------
# 7. 工具链回退
# --------------------------------------------------------------------------

class ToolchainFallbackTests(EdgeTestCase):

    def test_python_fallback_is_a_working_interpreter(self):
        cfg = {k: v for k, v in ojlib.DEFAULT_CONFIG.items() if k != "python"}
        resolved = ojlib.resolve_tool(cfg, "python")
        proc = subprocess.run([resolved, "--version"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(
            proc.returncode, 0,
            "config.json 没配 python 时回退到的 %r 不可用：%s"
            % (resolved, proc.stdout.decode("utf-8", "replace").strip()))


# --------------------------------------------------------------------------
# 8. duipai 端到端
# --------------------------------------------------------------------------

class DuipaiTests(EdgeTestCase):

    def _prepare(self, my_source, brute_source=CPP_ECHO_TOKENS):
        my_cpp = self.write_cpp("my.cpp", my_source)
        brute_cpp = self.write_cpp("brute.cpp", brute_source)
        gen = self.write_cpp("gen.py", GEN_PY)
        return my_cpp, brute_cpp, gen

    def test_duipai_saves_first_mismatch(self):
        my_cpp, brute_cpp, gen = self._prepare(CPP_ECHO_TOKENS_ALT)
        code, out_dir, log = self.run_duipai(my_cpp, brute_cpp, gen, count=3)
        self.assertEqual(code, 1, log)
        folders = sorted(out_dir.iterdir())
        self.assertEqual(len(folders), 1, "应当只保存第一组不一致的数据")
        folder = folders[0]
        for name in ("input.txt", "my.out", "brute.out", "my.stderr", "brute.stderr",
                     "info.json"):
            self.assertTrue((folder / name).exists(), "缺少 %s" % name)
        info = json.loads((folder / "info.json").read_text(encoding="utf-8"))
        self.assertEqual(info["reason"], "输出不一致")
        self.assertEqual(info["iteration"], 1)

    def test_duipai_all_match_returns_zero(self):
        my_cpp, brute_cpp, gen = self._prepare(CPP_ECHO_TOKENS)
        code, out_dir, log = self.run_duipai(my_cpp, brute_cpp, gen, count=3)
        self.assertEqual(code, 0, log)
        self.assertFalse(out_dir.exists() and any(out_dir.iterdir()),
                         "全部一致时不应该留下反例目录")

    def test_duipai_reports_runtime_error_of_my_program(self):
        my_cpp, brute_cpp, gen = self._prepare(CPP_DIV_ZERO)
        code, out_dir, log = self.run_duipai(my_cpp, brute_cpp, gen, count=1, tl=1.0)
        self.assertEqual(code, 1, log)
        folders = sorted(out_dir.iterdir())
        self.assertEqual(len(folders), 1)
        info = json.loads((folders[0] / "info.json").read_text(encoding="utf-8"))
        self.assertIn("运行错误", info["reason"],
                      "我的程序崩溃了，对拍却报成：%s" % info["reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
