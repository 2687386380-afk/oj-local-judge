# -*- coding: utf-8 -*-
"""公共模块：配置、工具链、编译、运行、输出比对。

只依赖 Python 标准库。judge.py / duipai.py / server.py 共用。
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROBLEMS_DIR = ROOT / "problems"
BUILD_DIR = ROOT / ".build"
CONFIG_PATH = ROOT / "config.json"

DEFAULT_CONFIG = {
    "gpp": r"C:\msys64\ucrt64\bin\g++.exe",
    "python": r"C:\msys64\ucrt64\bin\python.exe",
    "time_limit": 1.0,
    "compile_time_limit": 60.0,
}

PROBLEM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
MAX_DISPLAY = 200

# 编译选项白名单：std 只认这两个值，optimize 只认真正的 bool，其余一律拒绝。
# 参数最终会拼进 g++ 命令行，所以绝不能接受任何带空格 / 分号 / 管道的内容。
ALLOWED_CPP_STANDARDS = ("c++17", "c++20")
DEFAULT_CPP_STD = "c++17"

_IS_WINDOWS = os.name == "nt"
_SPAWN_LOCK = threading.Lock()   # 只在 CreateProcess 窗口内持锁，屏蔽崩溃弹窗并保证继承

if _IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _SEM_FAILCRITICALERRORS = 0x0001
    _SEM_NOGPFAULTERRORBOX = 0x0002
    _CREATE_SUSPENDED = 0x00000004
    _CREATE_NO_WINDOW = 0x08000000
    _TH32CS_SNAPTHREAD = 0x00000004
    _THREAD_SUSPEND_RESUME = 0x0002
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_VM_READ = 0x0010
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JobBasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JobExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JobBasicLimits),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _ThreadEntry32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    _k32 = ctypes.WinDLL("kernel32")
    _k32.SetErrorMode.restype = wintypes.UINT
    _k32.SetErrorMode.argtypes = [wintypes.UINT]
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _k32.QueryInformationJobObject.restype = wintypes.BOOL
    _k32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Thread32First.restype = wintypes.BOOL
    _k32.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    _k32.Thread32Next.restype = wintypes.BOOL
    _k32.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    _k32.OpenThread.restype = wintypes.HANDLE
    _k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.ResumeThread.restype = wintypes.DWORD
    _k32.ResumeThread.argtypes = [wintypes.HANDLE]

    _psapi = ctypes.WinDLL("psapi")
    _psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    _psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD]

    _PROCESS_SUSPEND_RESUME = 0x0800
    _ntdll = ctypes.WinDLL("ntdll")
    _ntdll.NtResumeProcess.restype = ctypes.c_long
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]


class JudgeError(Exception):
    """用法或数据错误（与被测程序本身无关）。"""


def setup_console():
    """把标准输出统一成 UTF-8，避免中文在 Windows 终端里乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            raise JudgeError(f"{CONFIG_PATH} 解析失败：{exc}")
        if not isinstance(data, dict):
            raise JudgeError(f"{CONFIG_PATH} 顶层必须是对象")
        for key in DEFAULT_CONFIG:
            if key in data:
                cfg[key] = data[key]
    return cfg


def _is_store_stub(path):
    """Microsoft Store 的 python.exe 是「应用执行别名」占位符，不能真正运行。"""
    text = str(path).lower().replace("/", "\\")
    name = Path(str(path)).name.lower()
    return "\\windowsapps\\" in text and name in ("python.exe", "python3.exe")


def _python_works(path):
    """真正执行一次 --version，确认候选解释器可用。"""
    try:
        proc = subprocess.run(
            [str(path), "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=20,
            creationflags=_CREATE_NO_WINDOW if _IS_WINDOWS else 0,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return proc.returncode == 0


def resolve_tool(cfg, key):
    """返回可用的工具路径：优先 config.json，其次 PATH（python 需通过 --version 校验）。"""
    configured = cfg.get(key)
    if configured:
        candidate = Path(str(configured))
        if candidate.exists() and not _is_store_stub(candidate):
            return str(configured)
    if key == "python":
        candidates = [sys.executable, shutil.which("python"), shutil.which("python3")]
        for path in candidates:
            if not path:
                continue
            candidate = Path(str(path))
            if not candidate.exists() or _is_store_stub(candidate):
                continue
            if _python_works(candidate):
                return str(candidate)
        raise JudgeError("找不到可用的 python，请在 config.json 里配置正确的路径")
    found = shutil.which("g++")
    if found:
        return found
    raise JudgeError(f"找不到 {key}，请在 config.json 里配置正确的路径")


# ---------- 题目 ----------

def problem_dir(problem_id):
    if not isinstance(problem_id, str) or not PROBLEM_ID_RE.match(problem_id):
        raise JudgeError(f"题号不合法：{problem_id!r}（只允许字母、数字、下划线、点、连字符）")
    base = PROBLEMS_DIR.resolve()
    target = (PROBLEMS_DIR / problem_id).resolve()
    if target.parent != base:
        raise JudgeError(f"题号不合法：{problem_id!r}")
    return target


def list_problems():
    if not PROBLEMS_DIR.is_dir():
        return []
    return sorted(
        d.name for d in PROBLEMS_DIR.iterdir()
        if d.is_dir() and PROBLEM_ID_RE.match(d.name)
    )


def problem_title(pdir):
    statement = pdir / "statement.md"
    if statement.exists():
        for line in read_text(statement).splitlines():
            line = line.strip()
            if line.startswith("#"):
                return line.lstrip("#").strip() or pdir.name
            if line:
                return line[:60]
    return pdir.name


def collect_tests(pdir):
    """返回 [(输入文件, 期望输出文件)]，按题号数字排序。"""
    tdir = pdir / "tests"
    if not tdir.is_dir():
        raise JudgeError(f"{pdir} 缺少 tests/ 目录")
    entries = []
    for f in tdir.iterdir():
        if not (f.is_file() and f.suffix == ".in"):
            continue
        stem = f.stem
        key = (0, int(stem), stem) if stem.isdigit() else (1, 0, stem)
        entries.append((key, f))
    entries.sort(key=lambda item: item[0])
    if not entries:
        raise JudgeError(f"{tdir} 里没有 .in 测例")
    cases, missing = [], []
    for _, fin in entries:
        fout = tdir / (fin.stem + ".out")
        if fout.exists():
            cases.append((fin, fout))
        else:
            missing.append(f"{fin.stem}.out")
    if missing:
        raise JudgeError("缺少期望输出文件：" + ", ".join(missing))
    return cases


# ---------- 文本与比对 ----------

def read_text(path):
    return Path(path).read_bytes().decode("utf-8", errors="replace")


def decode(data):
    return data.decode("utf-8", errors="replace")


def normalize_input_bytes(data):
    """输入把 CRLF 和单独的 CR 都归一化为 LF，避免换行符导致读入异常。"""
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def normalize_output(text):
    """忽略每行行尾空白，并去掉末尾空行。"""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def first_diff(expected_lines, actual_lines):
    """返回 (行号从1开始, 期望行, 实际行)；完全一致返回 None。缺失的行用 None 表示。"""
    for i in range(max(len(expected_lines), len(actual_lines))):
        exp = expected_lines[i] if i < len(expected_lines) else None
        act = actual_lines[i] if i < len(actual_lines) else None
        if exp != act:
            return i + 1, exp, act
    return None


def clip(text, limit=MAX_DISPLAY):
    if text is None:
        return None
    return text if len(text) <= limit else text[:limit] + "…"


def classify_wa(expected_lines, actual_lines, diff):
    """给 WA 自动归类一个原因，供复盘统计。"""
    _, exp, act = diff
    if not actual_lines:
        return "输出为空"
    if len(expected_lines) != len(actual_lines):
        return "输出行数不符"
    if exp is not None and act is not None:
        exp_tokens, act_tokens = exp.split(), act.split()
        if exp_tokens == act_tokens:
            return "格式差异（分隔符/多余字符）"
        if len(exp_tokens) == len(act_tokens):
            try:
                for a, b in zip(exp_tokens, act_tokens):
                    float(a)
                    float(b)
                return "数值错误"
            except ValueError:
                pass
    return "内容错误"


# ---------- Windows 进程树 / 崩溃弹窗 / 峰值内存 ----------

@contextlib.contextmanager
def _suppressed_error_dialogs():
    """在 CreateProcess 窗口内屏蔽系统错误弹窗，子进程继承该错误模式。

    WerFault.exe 一旦被拉起会继承被测程序的管道句柄，让 communicate() 等不到
    EOF，导致崩溃被误判成超时。SetErrorMode 是进程级设置，这里只在拉起子进程
    的瞬间持锁设置，随后立刻恢复，不影响父进程其他代码。
    """
    if not _IS_WINDOWS:
        yield
        return
    with _SPAWN_LOCK:
        previous = _k32.SetErrorMode(_SEM_FAILCRITICALERRORS | _SEM_NOGPFAULTERRORBOX)
        try:
            yield
        finally:
            _k32.SetErrorMode(previous)


def _create_kill_on_close_job():
    """KILL_ON_JOB_CLOSE：Job 句柄关闭时自动杀掉其中残留的全部进程。"""
    if not _IS_WINDOWS:
        return None
    job = _k32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _JobExtendedLimits()
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = _k32.SetInformationJobObject(
        job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(info), ctypes.sizeof(info))
    if not ok:
        _k32.CloseHandle(job)
        return None
    return job


def _close_job(job):
    if job:
        _k32.CloseHandle(job)


def _assign_process_to_job(job, pid):
    if not job:
        return False
    handle = _k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, int(pid))
    if not handle:
        return False
    try:
        return bool(_k32.AssignProcessToJobObject(job, handle))
    finally:
        _k32.CloseHandle(handle)


def _terminate_job(job):
    if not job:
        return False
    return bool(_k32.TerminateJobObject(job, 1))


def _resume_process(pid):
    """恢复 CREATE_SUSPENDED 创建的主线程（按进程枚举线程，全部 Resume 一次）。

    Toolhelp 快照在系统线程频繁变动时可能临时失败，失败时重试并用
    NtResumeProcess 兜底，确保子进程不会卡在挂起状态。
    """
    if not _IS_WINDOWS:
        return False
    for _ in range(5):
        snapshot = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPTHREAD, 0)
        if not snapshot or snapshot == _INVALID_HANDLE_VALUE:
            time.sleep(0.01)
            continue
        resumed = False
        try:
            entry = _ThreadEntry32()
            entry.dwSize = ctypes.sizeof(_ThreadEntry32)
            ok = _k32.Thread32First(snapshot, ctypes.byref(entry))
            while ok:
                if entry.th32OwnerProcessID == int(pid):
                    thread = _k32.OpenThread(_THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                    if thread:
                        _k32.ResumeThread(thread)
                        _k32.CloseHandle(thread)
                        resumed = True
                ok = _k32.Thread32Next(snapshot, ctypes.byref(entry))
        finally:
            _k32.CloseHandle(snapshot)
        if resumed:
            return True
        time.sleep(0.01)
    handle = _k32.OpenProcess(_PROCESS_SUSPEND_RESUME, False, int(pid))
    if not handle:
        return False
    try:
        return _ntdll.NtResumeProcess(handle) == 0
    finally:
        _k32.CloseHandle(handle)


def _open_process_query(pid):
    if not _IS_WINDOWS:
        return None
    handle = _k32.OpenProcess(
        _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ, False, int(pid))
    return handle or None


def _job_peak_bytes(job):
    if not job:
        return None
    info = _JobExtendedLimits()
    ok = _k32.QueryInformationJobObject(
        job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(info), ctypes.sizeof(info), None)
    if not ok:
        return None
    return int(info.PeakJobMemoryUsed) or None


def _process_peak_bytes(handle):
    if not handle:
        return None
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
    if not _psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return None
    return int(counters.PeakWorkingSetSize) or None


def _peak_memory_kb(job, process_handle):
    """优先取 Job 的 PeakJobMemoryUsed（含整棵进程树），退化为进程 PeakWorkingSetSize。"""
    raw = _job_peak_bytes(job)
    if raw is None:
        raw = _process_peak_bytes(process_handle)
    if raw is None:
        return None
    return max(1, (int(raw) + 1023) // 1024)


def _popen_suspended_in_job(cmd, **kwargs):
    """Windows 下挂起创建子进程 → 加入 Job → 恢复运行，返回 (proc, job, 进程句柄)。

    先挂起再入 Job，避免子进程在入 Job 前自己拉起孙进程导致逃脱监控。
    Job 创建或分配失败时降级：任务仍正常跑，超时改由 taskkill /F /T 查杀。
    """
    job = _create_kill_on_close_job()
    try:
        with _suppressed_error_dialogs():
            proc = subprocess.Popen(cmd, creationflags=_CREATE_SUSPENDED, **kwargs)
    except OSError:
        _close_job(job)
        raise
    if job is not None and not _assign_process_to_job(job, proc.pid):
        _close_job(job)
        job = None
    process_handle = _open_process_query(proc.pid)
    if not _resume_process(proc.pid):
        try:
            proc.kill()
            proc.wait(timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
        if process_handle:
            _k32.CloseHandle(process_handle)
        _close_job(job)
        raise OSError(f"无法恢复被挂起的子进程 {proc.pid}")
    return proc, job, process_handle


def _kill_process_tree(proc, job):
    """立即杀死整棵进程树：优先 TerminateJobObject，降级 taskkill /F /T。"""
    if _terminate_job(job):
        return
    if _IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                creationflags=_CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _collect_after_kill(proc):
    """进程树已被杀后收集管道里已产生的输出，并保证子进程被 wait 回收。"""
    try:
        out, err = proc.communicate(timeout=10.0)
        return out or b"", err or b""
    except (subprocess.TimeoutExpired, OSError, ValueError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=10.0)
    except (subprocess.TimeoutExpired, OSError):
        pass
    out = b"".join(getattr(proc, "_stdout_buff", None) or [])
    err = b"".join(getattr(proc, "_stderr_buff", None) or [])
    for stream, thread in (
            (proc.stdout, getattr(proc, "stdout_thread", None)),
            (proc.stderr, getattr(proc, "stderr_thread", None)),
            (proc.stdin, getattr(proc, "_stdin_thread", None))):
        if stream is not None and (thread is None or not thread.is_alive()):
            try:
                stream.close()
            except OSError:
                pass
    return out, err


# ---------- 编译与运行 ----------

def new_build_dir():
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    path = BUILD_DIR / f"b-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    path.mkdir()
    return path


def remove_dir(path):
    shutil.rmtree(path, ignore_errors=True)


def _compile_failure(message, cmd, started, stderr_text=""):
    return {
        "ok": False,
        "output": message,
        "warnings": "",
        "stderr": stderr_text,
        "seconds": time.perf_counter() - started,
        "command": " ".join(str(part) for part in cmd),
    }


def normalize_compile_options(std=None, optimize=None):
    """校验并补全编译选项，返回 (std, optimize)。

    std 必须是 ALLOWED_CPP_STANDARDS 里的字符串，optimize 必须是 bool；
    两者都是白名单，绝不透传任何用户输入到 g++ 命令行。
    """
    if std is None:
        std = DEFAULT_CPP_STD
    if not isinstance(std, str) or std not in ALLOWED_CPP_STANDARDS:
        raise JudgeError(
            f"不支持的 C++ 标准：{std!r}（只允许 {' / '.join(ALLOWED_CPP_STANDARDS)}）")
    if optimize is None:
        optimize = True
    if not isinstance(optimize, bool):
        raise JudgeError(f"optimize 必须是布尔值：{optimize!r}")
    return std, optimize


def compile_cpp(cpp_path, exe_path, cfg, std=None, optimize=None):
    gpp = resolve_tool(cfg, "gpp")
    std, optimize = normalize_compile_options(std, optimize)
    exe_path = Path(exe_path)
    exe_path.parent.mkdir(parents=True, exist_ok=True)
    if exe_path.exists():
        exe_path.unlink()
    cmd = [gpp, f"-std={std}"]
    if optimize:
        cmd.append("-O2")
    cmd += ["-Wall", "-Wextra", "-o", str(exe_path), str(cpp_path)]
    limit = float(cfg.get("compile_time_limit", 60.0))
    started = time.perf_counter()
    if _IS_WINDOWS:
        try:
            proc, job, process_handle = _popen_suspended_in_job(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            return _compile_failure(f"无法调用 g++：{exc}", cmd, started)
        try:
            try:
                data, _ = proc.communicate(timeout=limit)
                timed_out = False
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_process_tree(proc, job)
                data, _ = _collect_after_kill(proc)
        finally:
            if process_handle:
                _k32.CloseHandle(process_handle)
            _close_job(job)
    else:
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            return _compile_failure(f"无法调用 g++：{exc}", cmd, started)
        try:
            data, _ = proc.communicate(timeout=limit)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            data, _ = _collect_after_kill(proc)

    text = decode(data or b"")
    if timed_out:
        try:
            exe_path.unlink()
        except OSError:
            pass
        return {
            "ok": False,
            "output": f"编译超时（超过 {limit} 秒）",
            "warnings": "",
            "stderr": text,
            "seconds": time.perf_counter() - started,
            "command": " ".join(str(part) for part in cmd),
        }
    ok = proc.returncode == 0 and exe_path.exists()
    return {
        "ok": ok,
        "output": text,
        "warnings": text if ok else "",
        "stderr": text,
        "seconds": time.perf_counter() - started,
        "command": " ".join(str(part) for part in cmd),
    }


def run_program(exe_path, input_bytes, time_limit):
    started = time.perf_counter()
    if _IS_WINDOWS:
        return _run_program_windows(exe_path, input_bytes, time_limit, started)
    return _run_program_posix(exe_path, input_bytes, time_limit, started)


def _run_program_windows(exe_path, input_bytes, time_limit, started):
    try:
        proc, job, process_handle = _popen_suspended_in_job(
            [str(exe_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return {
            "status": "ERROR",
            "returncode": None,
            "stdout": b"",
            "stderr": str(exc).encode("utf-8", "replace"),
            "seconds": time.perf_counter() - started,
            "peak_memory_kb": None,
        }
    try:
        try:
            out, err = proc.communicate(input=input_bytes, timeout=time_limit)
            status = "OK"
            out, err = out or b"", err or b""
        except subprocess.TimeoutExpired:
            status = "TLE"
            _kill_process_tree(proc, job)
            out, err = _collect_after_kill(proc)
        peak_kb = _peak_memory_kb(job, process_handle)
    finally:
        if process_handle:
            _k32.CloseHandle(process_handle)
        _close_job(job)
    return {
        "status": status,
        "returncode": proc.returncode,
        "stdout": out,
        "stderr": err,
        "seconds": time.perf_counter() - started,
        "peak_memory_kb": peak_kb,
    }


def _run_program_posix(exe_path, input_bytes, time_limit, started):
    try:
        proc = subprocess.Popen(
            [str(exe_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        return {
            "status": "ERROR",
            "returncode": None,
            "stdout": b"",
            "stderr": str(exc).encode("utf-8", "replace"),
            "seconds": time.perf_counter() - started,
            "peak_memory_kb": None,
        }
    try:
        try:
            out, err = proc.communicate(input=input_bytes, timeout=time_limit)
            status = "OK"
            out, err = out or b"", err or b""
        except subprocess.TimeoutExpired:
            status = "TLE"
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            out, err = _collect_after_kill(proc)
    finally:
        try:
            proc.wait(timeout=10.0)
        except (subprocess.TimeoutExpired, OSError):
            pass
    return {
        "status": status,
        "returncode": proc.returncode,
        "stdout": out,
        "stderr": err,
        "seconds": time.perf_counter() - started,
        "peak_memory_kb": None,
    }
