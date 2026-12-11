# -*- coding: utf-8 -*-
"""server.py —— 本地刷题 / 机试工作台（默认 http://127.0.0.1:8095）。

只监听本机；后端只用 Python 标准库，前端是 web/ 下的纯静态文件。
包含三种模式：
  * 单题练习：直接对 problems/<题号> 提交代码，自测运行、测例详情、练习历史；
  * 限时机试：选 3 题 + 倒计时 + 提交历史 + 复盘 review.md；
  * 可视化对拍：我的程序 vs 暴力对照 + 随机数据生成器，抓到的反例可一键沉淀成测例。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import judge as judge_mod
import duipai as duipai_mod
import ojlib

CONTESTS_DIR = ojlib.ROOT / "contests"
PRACTICE_DIR = ojlib.ROOT / "practice"
WEB_DIR = ojlib.ROOT / "web"
SELFTEST_DIR = ojlib.ROOT / "selftest"
CONTEST_ID_RE = re.compile(r"^\d{8}-\d{6}(-\d+)?$")
CASE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")   # 测例文件名（不含扩展名），防目录穿越
PROTECTED_PROBLEMS = frozenset({"demo-apb", "demo-sum"})   # 内置演示题，删除会破坏自测基线
LOCK = threading.Lock()            # 比赛数据读写的全局锁
PRACTICE_LOCK = threading.Lock()   # 练习历史的轻量锁（不覆盖评测过程）
CASE_LOCK = threading.Lock()       # 追加测例时防止两个请求抢同一个编号
CFG = None
VERBOSE = False

MAX_CODE_CHARS = 500000
MAX_STDIN_BYTES = 4 * 1024 * 1024
STREAM_LIMIT = 64 * 1024           # 自测运行的 stdout/stderr 截断上限
SAMPLE_COUNT = 2                   # /samples 返回前几组测试点

DUIPAI_MAX_COUNT = 200             # 一次对拍最多跑多少组
DUIPAI_MAX_TL = 10.0               # 单次运行的时限上限（秒）
DUIPAI_WALL_LIMIT = 180.0          # 整场对拍的墙钟上限，防止卡死
MAX_CASE_BYTES = 1024 * 1024       # 单个测例文件的大小上限
MAX_BATCH_BYTES = 4 * 1024 * 1024  # 批量导入一次粘贴的文本上限
MAX_BATCH_CASES = 100              # 批量导入一次最多多少组
BATCH_MARKER_RE = re.compile(r"^\s*===\s*(IN|OUT)\s*===\s*$", re.IGNORECASE)

MANUAL_REASONS = [
    "边界条件",
    "读题/题意理解",
    "算法思路错误",
    "数据范围/溢出",
    "格式/输出",
    "初始化/清零",
    "特殊情况遗漏",
    "其他",
]

# 提交记录里每个测例保存/透传的字段
TEST_FIELDS = (
    "name", "verdict", "seconds", "peak_memory_kb", "line", "expected", "actual",
    "reason", "returncode", "stderr", "input_preview", "expected_preview",
    "actual_preview", "diff",
)

NEW_PROBLEM_TEMPLATE = """# {pid}

（把题面粘贴到这里，替换本段文字）

## 输入格式

## 输出格式

## 数据范围
"""

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


def _cfg():
    global CFG
    if CFG is None:
        CFG = ojlib.load_config()
    return CFG


# ---------- 时间格式 ----------

def fmt_clock(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def fmt_dur(seconds):
    if seconds is None:
        return "—"
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def test_records(res):
    out = []
    for t in res["tests"]:
        item = {key: t[key] for key in TEST_FIELDS if key in t}
        item["seconds"] = round(t["seconds"], 3)
        out.append(item)
    return out


def compile_options(body):
    """从请求体里取出编译选项并做白名单校验，返回 (std, optimize)。

    非法值一律抛 JudgeError（400），绝不把用户输入拼进 g++ 命令行。
    """
    return ojlib.normalize_compile_options(body.get("std"), body.get("optimize"))


def normalize_case_text(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text if (text.endswith("\n") or not text) else text + "\n"


def _trim_blank_edges(lines):
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def parse_batch_cases(text):
    """把「=== IN === / === OUT ===」分隔的文本拆成 [(输入, 期望输出)]。

    格式（标记大小写不敏感，标记前后允许空行）：
        === IN ===
        1 2
        === OUT ===
        3
        === IN ===
        ...
    """
    if not isinstance(text, str):
        raise ojlib.JudgeError("批量导入内容必须是字符串")
    if not text.strip():
        raise ojlib.JudgeError("批量导入内容为空")
    if len(text.encode("utf-8")) > MAX_BATCH_BYTES:
        raise ojlib.JudgeError("批量导入内容太大（上限 4MB）")

    sections = []          # [[标记, [正文行]]]
    for number, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        marker = BATCH_MARKER_RE.match(line)
        if marker:
            sections.append([marker.group(1).upper(), []])
            continue
        if not sections:
            if line.strip():
                raise ojlib.JudgeError(f"第 {number} 行不是 === IN === / === OUT === 分隔标记")
            continue
        sections[-1][1].append(line)

    if not sections:
        raise ojlib.JudgeError("没有找到 === IN === / === OUT === 分隔标记")
    for index, (kind, _lines) in enumerate(sections):
        want = "IN" if index % 2 == 0 else "OUT"
        if kind != want:
            raise ojlib.JudgeError(f"第 {index // 2 + 1} 组的分隔标记顺序不对：应为 === {want} ===")
    if len(sections) % 2:
        raise ojlib.JudgeError(f"第 {len(sections) // 2 + 1} 组缺少 === OUT ===")

    groups = []
    for index in range(0, len(sections), 2):
        number = index // 2 + 1
        data = "\n".join(_trim_blank_edges(sections[index][1]))
        expected = "\n".join(_trim_blank_edges(sections[index + 1][1]))
        if not data.strip() and not expected.strip():
            raise ojlib.JudgeError(f"第 {number} 组输入和期望输出不能同时为空")
        if (len(data.encode("utf-8")) > MAX_CASE_BYTES
                or len(expected.encode("utf-8")) > MAX_CASE_BYTES):
            raise ojlib.JudgeError(f"第 {number} 组测例太大（上限 1MB）")
        groups.append((data, expected))
    if len(groups) > MAX_BATCH_CASES:
        raise ojlib.JudgeError(f"一次最多导入 {MAX_BATCH_CASES} 组测例")
    return groups


# ---------- 比赛存取 ----------

def contest_dir(cid):
    if not isinstance(cid, str) or not CONTEST_ID_RE.match(cid):
        raise ojlib.JudgeError(f"比赛编号不合法：{cid!r}")
    return CONTESTS_DIR / cid


def load_contest(cid):
    path = contest_dir(cid) / "contest.json"
    if not path.is_file():
        raise ojlib.JudgeError(f"比赛不存在：{cid}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_contest(contest):
    cdir = contest_dir(contest["id"])
    cdir.mkdir(parents=True, exist_ok=True)
    tmp = cdir / "contest.json.tmp"
    tmp.write_text(json.dumps(contest, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(cdir / "contest.json")


def summarize(contest):
    out = {}
    for pid in contest["problem_ids"]:
        mine = [s for s in contest["submissions"] if s["problem_id"] == pid]
        acs = [s for s in mine if s["verdict"] == "AC"]
        out[pid] = {
            "submissions": len(mine),
            "ac": bool(acs),
            "first_ac_offset": acs[0]["offset_seconds"] if acs else None,
            "first_submit_offset": mine[0]["offset_seconds"] if mine else None,
            "last_submit_offset": mine[-1]["offset_seconds"] if mine else None,
            "final_verdict": "AC" if acs else (mine[-1]["verdict"] if mine else None),
        }
    return out


def reason_text(sub):
    if sub["verdict"] == "AC":
        return "—"
    if sub.get("manual_reason"):
        return f"{sub['manual_reason']}（手动）"
    return sub.get("auto_reason") or "—"


def build_review(contest):
    subs = contest["submissions"]
    summary = summarize(contest)
    pids = contest["problem_ids"]
    ac_count = sum(1 for pid in pids if summary[pid]["ac"])
    finished_at = contest.get("finished_at") or contest["end_time"]

    lines = [
        f"# 机试复盘：{contest['id']}",
        "",
        f"- 开始时间：{fmt_clock(contest['start_time'])}",
        f"- 结束时间：{fmt_clock(finished_at)}",
        f"- 计划时长：{fmt_dur(contest['end_time'] - contest['start_time'])}",
        f"- 实际用时：{fmt_dur(finished_at - contest['start_time'])}",
        f"- 题目（{len(pids)}）：" + "、".join(pids),
        f"- 通过：{ac_count} / {len(pids)} 题（每题全部测例 AC 才算通过）",
        f"- 提交总数：{len(subs)} 次",
        "",
        "## 总览",
        "",
        "| 题目 | 结果 | 提交次数 | 首次提交 | 首次 AC | 用时 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for pid in pids:
        s = summary[pid]
        result = "AC" if s["ac"] else (s["final_verdict"] or "未提交")
        used = s["first_ac_offset"] if s["ac"] else s["last_submit_offset"]
        lines.append(
            f"| {pid} | {result} | {s['submissions']} | {fmt_dur(s['first_submit_offset'])}"
            f" | {fmt_dur(s['first_ac_offset'])} | {fmt_dur(used)} |"
        )
    lines += [
        "",
        "> 用时：AC 的题目取首次 AC 时间；未 AC 的题目取最后一次提交时间；未提交的题目记为 —。",
        "",
        "## 每题详情",
        "",
    ]

    for pid in pids:
        s = summary[pid]
        mine = [x for x in subs if x["problem_id"] == pid]
        result = "AC" if s["ac"] else (s["final_verdict"] or "未提交")
        used = s["first_ac_offset"] if s["ac"] else s["last_submit_offset"]
        lines += [
            f"### {pid}",
            "",
            f"- 最终结果：{result}",
            f"- 提交次数：{len(mine)}",
            f"- 首次 AC：{fmt_dur(s['first_ac_offset'])}",
            f"- 用时：{fmt_dur(used)}",
            "",
        ]
        if mine:
            lines += [
                "| # | 提交时间 | 结果 | 通过测例 | 原因 |",
                "| --- | --- | --- | --- | --- |",
            ]
            for x in mine:
                lines.append(
                    f"| {x['id']} | {fmt_dur(x['offset_seconds'])} | {x['verdict']}"
                    f" | {x['passed']}/{x['total']} | {reason_text(x)} |"
                )
        else:
            lines.append("没有提交。")
        lines.append("")

    was = [x for x in subs if x["verdict"] == "WA"]
    lines += ["## WA 原因分布", ""]
    if not was:
        lines.append("本次没有 WA。")
    else:
        counts = {}
        for x in was:
            key = reason_text(x)
            counts[key] = counts.get(key, 0) + 1
        lines += [
            f"共 {len(was)} 次 WA。",
            "",
            "| 原因 | 次数 | 占比 |",
            "| --- | --- | --- |",
        ]
        for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"| {key} | {count} | {count / len(was) * 100:.1f}% |")
        lines += ["", "> 未手动标注的原因由工具根据首个不一致行自动判定。"]

    lines += [
        "",
        "## 其他失败类型",
        "",
        "| 类型 | 次数 |",
        "| --- | --- |",
    ]
    for verdict in ("TLE", "RE", "CE"):
        lines.append(f"| {verdict} | {sum(1 for x in subs if x['verdict'] == verdict)} |")
    lines.append("")
    return "\n".join(lines) + "\n"


def write_review(contest):
    cdir = contest_dir(contest["id"])
    cdir.mkdir(parents=True, exist_ok=True)
    path = cdir / "review.md"
    path.write_text(build_review(contest), encoding="utf-8")
    try:
        contest["review_path"] = str(path.relative_to(ojlib.ROOT)).replace("\\", "/")
    except ValueError:
        contest["review_path"] = str(path).replace("\\", "/")


def read_review(contest):
    path = contest_dir(contest["id"]) / "review.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def finalize(contest, finished_at):
    contest["status"] = "finished"
    contest["finished_at"] = finished_at
    write_review(contest)


def contest_state(contest):
    """调用方必须持有 LOCK。超时自动结束并生成复盘。"""
    now = time.time()
    if contest["status"] == "running" and now >= contest["end_time"]:
        finalize(contest, contest["end_time"])
        save_contest(contest)
    state = dict(contest)
    state["server_now"] = now
    state["remaining_seconds"] = max(0, int(contest["end_time"] - now))
    state["summary"] = summarize(contest)
    state["problems"] = []
    for pid in contest["problem_ids"]:
        pdir = ojlib.problem_dir(pid)
        state["problems"].append({
            "id": pid,
            "title": ojlib.problem_title(pdir),
            "time_limit": judge_mod.resolve_time_limit(pdir, _cfg()),
        })
    return state


# ---------- 题目 API ----------

def api_problems():
    items = []
    for pid in ojlib.list_problems():
        pdir = ojlib.problem_dir(pid)
        try:
            tests = len(ojlib.collect_tests(pdir))
        except ojlib.JudgeError:
            tests = 0
        items.append({
            "id": pid,
            "title": ojlib.problem_title(pdir),
            "tests": tests,
            "time_limit": judge_mod.resolve_time_limit(pdir, _cfg()),
        })
    return {"problems": items, "manual_reasons": MANUAL_REASONS}


def api_statement(pid):
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    path = pdir / "statement.md"
    text = ojlib.read_text(path) if path.exists() else "（这道题还没有题面）"
    return {"id": pid, "title": ojlib.problem_title(pdir), "statement": text}


def api_samples(pid):
    """前 SAMPLE_COUNT 组测试点的输入/输出预览（练习模式一键填充样例用）。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    try:
        cases = ojlib.collect_tests(pdir)
    except ojlib.JudgeError:
        cases = []
    samples = []
    for fin, fout in cases[:SAMPLE_COUNT]:
        data = ojlib.normalize_input_bytes(fin.read_bytes())
        samples.append({
            "name": fin.name,
            "input": ojlib.clip(ojlib.decode(data), 4000),
            "output": ojlib.clip(ojlib.read_text(fout), 4000),
        })
    return {"id": pid, "samples": samples}


def api_update_statement(pid, body):
    """二次编辑题面：整篇覆盖写入 statement.md。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    statement = body.get("statement")
    if not isinstance(statement, str) or not statement.strip():
        raise ojlib.JudgeError("题面必须是非空字符串")
    with LOCK:
        with open(pdir / "statement.md", "w", encoding="utf-8", newline="\n") as f:
            f.write(statement)
        title = ojlib.problem_title(pdir)
    return {"id": pid, "title": title, "statement": statement}


def _paired_cases(pdir):
    """tests/ 下配对成功的 (输入文件, 期望输出文件)，按题号数字排序。"""
    tdir = pdir / "tests"
    entries = []
    if tdir.is_dir():
        for f in tdir.iterdir():
            if not (f.is_file() and f.suffix == ".in"):
                continue
            fout = tdir / (f.stem + ".out")
            if not fout.is_file():
                continue
            key = (0, int(f.stem), f.stem) if f.stem.isdigit() else (1, 0, f.stem)
            entries.append((key, f, fout))
    entries.sort(key=lambda item: item[0])
    return [(fin, fout) for _, fin, fout in entries]


def api_cases(pid):
    """列出该题全部配对测例的输入 / 期望输出预览。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    cases = []
    for fin, fout in _paired_cases(pdir):
        data = ojlib.normalize_input_bytes(fin.read_bytes())
        cases.append({
            "name": fin.stem,
            "input_preview": ojlib.clip(ojlib.decode(data), 4000),
            "output_preview": ojlib.clip(ojlib.read_text(fout), 4000),
        })
    return {"id": pid, "cases": cases, "count": len(cases)}


def api_delete_case(pid, name):
    """删除一组测例（<name>.in + <name>.out），返回剩余测例数。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    if not isinstance(name, str) or not CASE_NAME_RE.fullmatch(name):
        raise ojlib.JudgeError(f"测例名不合法：{name!r}")
    tdir = pdir / "tests"
    with CASE_LOCK:
        targets = [tdir / f"{name}.in", tdir / f"{name}.out"]
        if not any(path.is_file() for path in targets):
            raise ojlib.JudgeError(f"测例不存在：{name}")
        for path in targets:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise ojlib.JudgeError(f"删除测例失败：{exc}")
        remaining = len(_paired_cases(pdir))
    return {"id": pid, "name": name, "remaining": remaining}


def api_case(pid, name):
    """读出某一组测例的完整输入 / 期望输出（就地编辑前先取原文，避免被预览截断）。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    if not isinstance(name, str) or not CASE_NAME_RE.fullmatch(name):
        raise ojlib.JudgeError(f"测例名不合法：{name!r}")
    fin, fout = pdir / "tests" / f"{name}.in", pdir / "tests" / f"{name}.out"
    if not (fin.is_file() and fout.is_file()):
        raise ojlib.JudgeError(f"测例不存在：{name}")
    return {
        "id": pid,
        "name": name,
        "input": ojlib.decode(ojlib.normalize_input_bytes(fin.read_bytes())),
        "output": ojlib.read_text(fout),
    }


def api_update_case(pid, name, body):
    """直接改写已有测试点 <name>.in / <name>.out（UTF-8 + \\n 换行）。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    if not isinstance(name, str) or not CASE_NAME_RE.fullmatch(name):
        raise ojlib.JudgeError(f"测例名不合法：{name!r}")
    data = body.get("input")
    expected = body.get("output")
    if data is None and expected is None:
        raise ojlib.JudgeError("input / output 至少要提供一个")
    for key, value in (("input", data), ("output", expected)):
        if value is None:
            continue
        if not isinstance(value, str):
            raise ojlib.JudgeError(f"{key} 必须是字符串")
        if len(value.encode("utf-8")) > MAX_CASE_BYTES:
            raise ojlib.JudgeError("测例太大（上限 1MB）")
    if data is not None and expected is not None and not data.strip() and not expected.strip():
        raise ojlib.JudgeError("输入和期望输出不能同时为空")

    def normalize(text):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return text if (text.endswith("\n") or not text) else text + "\n"

    tdir = pdir / "tests"
    with CASE_LOCK:
        fin, fout = tdir / f"{name}.in", tdir / f"{name}.out"
        if not (fin.is_file() and fout.is_file()):
            raise ojlib.JudgeError(f"测例不存在：{name}")
        try:
            for path, text in ((fin, data), (fout, expected)):
                if text is None:
                    continue
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(normalize(text))
        except OSError as exc:
            raise ojlib.JudgeError(f"写入测例失败：{exc}")
        result = {
            "id": pid,
            "name": name,
            "input": ojlib.decode(ojlib.normalize_input_bytes(fin.read_bytes())),
            "output": ojlib.read_text(fout),
        }
    return result


def api_delete_problem(pid):
    """删除整道题目目录；内置演示题受保护，题号不合法 / 路径穿越一律拒绝。"""
    pdir = ojlib.problem_dir(pid)
    if pid in PROTECTED_PROBLEMS:
        raise ojlib.JudgeError(f"内置演示题不能删除：{pid}")
    if not pdir.is_dir() or pdir.is_symlink():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    with LOCK:
        try:
            shutil.rmtree(pdir)
        except OSError as exc:
            raise ojlib.JudgeError(f"删除题目失败：{exc}")
    return {"id": pid, "deleted": True}


def api_create_problem(body):
    pid = body.get("id")
    pdir = ojlib.problem_dir(pid)
    if pdir.exists():
        raise ojlib.JudgeError(f"题目已存在：{pid}")
    statement = body.get("statement")
    if statement is not None and not isinstance(statement, str):
        raise ojlib.JudgeError("题面必须是字符串")
    samples = body.get("samples") or []
    if not isinstance(samples, list):
        raise ojlib.JudgeError("samples 必须是数组")
    if len(samples) > 50:
        raise ojlib.JudgeError("样例太多（上限 50 组）")
    prepared = []
    for index, sample in enumerate(samples, 1):
        if not isinstance(sample, dict):
            raise ojlib.JudgeError(f"第 {index} 组样例格式不对")
        data = sample.get("input", "")
        expected = sample.get("output", "")
        if not isinstance(data, str) or not isinstance(expected, str):
            raise ojlib.JudgeError(f"第 {index} 组样例的输入/输出必须是字符串")
        if not expected.strip():
            raise ojlib.JudgeError(f"第 {index} 组样例缺少期望输出")
        prepared.append((data, expected))
    limit = body.get("time_limit")
    if limit is not None:
        try:
            limit = float(limit)
        except (TypeError, ValueError):
            raise ojlib.JudgeError("时限必须是数字")
        if not (limit > 0):
            raise ojlib.JudgeError("时限必须大于 0")

    def normalize(text):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return text if text.endswith("\n") or not text else text + "\n"

    (pdir / "tests").mkdir(parents=True)
    text = statement if (isinstance(statement, str) and statement.strip()) \
        else NEW_PROBLEM_TEMPLATE.format(pid=pid)
    with open(pdir / "statement.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    for index, (data, expected) in enumerate(prepared, 1):
        for suffix, chunk in ((".in", data), (".out", expected)):
            with open(pdir / "tests" / f"{index}{suffix}", "w",
                      encoding="utf-8", newline="\n") as f:
                f.write(normalize(chunk))
    if limit is not None:
        meta = {"time_limit": limit}
        with open(pdir / "meta.json", "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(meta, ensure_ascii=False, indent=2))
    return {"problem": {
        "id": pid,
        "title": ojlib.problem_title(pdir),
        "tests": len(prepared),
        "time_limit": judge_mod.resolve_time_limit(pdir, _cfg()),
    }}


# ---------- 比赛 API ----------

def api_contests():
    items = []
    now = time.time()
    if CONTESTS_DIR.is_dir():
        for cdir in sorted(CONTESTS_DIR.iterdir(), reverse=True):
            if not (cdir.is_dir() and CONTEST_ID_RE.match(cdir.name)):
                continue
            try:
                contest = json.loads((cdir / "contest.json").read_text(encoding="utf-8"))
            except Exception:
                continue
            summary = summarize(contest)
            status = contest["status"]
            if status == "running" and now >= contest["end_time"]:
                status = "finished"
            items.append({
                "id": contest["id"],
                "start_time": contest["start_time"],
                "status": status,
                "problem_ids": contest["problem_ids"],
                "submissions": len(contest["submissions"]),
                "ac_count": sum(1 for pid in contest["problem_ids"] if summary[pid]["ac"]),
                "review_path": contest.get("review_path"),
            })
    return {"contests": items}


def api_create_contest(body):
    ids = body.get("problem_ids")
    if not isinstance(ids, list) or not ids:
        raise ojlib.JudgeError("至少选择 1 道题")
    if len(ids) > 20:
        raise ojlib.JudgeError("题目太多")
    picked = []
    for pid in ids:
        if not isinstance(pid, str):
            raise ojlib.JudgeError("题号必须是字符串")
        pdir = ojlib.problem_dir(pid)
        if not pdir.is_dir():
            raise ojlib.JudgeError(f"题目不存在：{pid}")
        ojlib.collect_tests(pdir)
        if pid not in picked:
            picked.append(pid)

    try:
        minutes = float(body.get("duration_minutes", 120))
    except (TypeError, ValueError):
        raise ojlib.JudgeError("时长必须是数字")
    if not 0 < minutes <= 600:
        raise ojlib.JudgeError("时长必须在 0 到 600 分钟之间")

    now = time.time()
    base = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    cid, suffix = base, 1
    while (CONTESTS_DIR / cid).exists():
        suffix += 1
        cid = f"{base}-{suffix}"

    contest = {
        "id": cid,
        "problem_ids": picked,
        "duration_seconds": int(minutes * 60),
        "start_time": now,
        "end_time": now + minutes * 60,
        "status": "running",
        "finished_at": None,
        "review_path": None,
        "submissions": [],
    }
    (CONTESTS_DIR / cid / "submissions").mkdir(parents=True)
    save_contest(contest)
    return {"contest": contest_state(contest)}


def make_submission(contest, pid, rel_path, res, now):
    failing = [t for t in res["tests"] if t["verdict"] != "AC"]
    detail = None
    if failing:
        first = failing[0]
        detail = {
            key: first.get(key)
            for key in ("name", "verdict", "line", "expected", "actual", "returncode", "stderr")
        }
    if res["verdict"] == "AC":
        auto_reason = None
    elif res["verdict"] == "WA":
        auto_reason = res.get("reason") or "内容错误"
    else:
        auto_reason = judge_mod.FIXED_REASON.get(res["verdict"], res["verdict"])
    comp = res["compile"] or {}
    return {
        "id": len(contest["submissions"]) + 1,
        "problem_id": pid,
        "time": now,
        "offset_seconds": int(now - contest["start_time"]),
        "verdict": res["verdict"],
        "passed": res["passed"],
        "total": res["total"],
        "time_limit": res["time_limit"],
        "auto_reason": auto_reason,
        "manual_reason": None,
        "code_path": rel_path,
        "peak_memory_kb": res.get("peak_memory_kb"),
        "tests": test_records(res),
        "detail": detail,
        "compile_output": ojlib.clip((comp.get("output") or "").strip(), 4000),
        "compile_warnings": ojlib.clip((comp.get("warnings") or "").strip(), 4000),
        "compile_seconds": round(comp.get("seconds") or 0, 3),
    }


def api_submit(cid, body):
    with LOCK:
        contest = load_contest(cid)
        now = time.time()
        if contest["status"] == "running" and now >= contest["end_time"]:
            finalize(contest, contest["end_time"])
            save_contest(contest)
        if contest["status"] != "running":
            raise ojlib.JudgeError("比赛已结束，不能再提交")

        pid = body.get("problem_id")
        if not isinstance(pid, str) or pid not in contest["problem_ids"]:
            raise ojlib.JudgeError(f"这道题不在本场比赛中：{pid}")
        code = body.get("code")
        if not isinstance(code, str) or not code.strip():
            raise ojlib.JudgeError("代码为空")
        if len(code) > MAX_CODE_CHARS:
            raise ojlib.JudgeError("代码太长")
        std, optimize = compile_options(body)

        index = len(contest["submissions"]) + 1
        rel_path = f"submissions/{index:03d}_{pid}.cpp"
        path = contest_dir(cid) / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(code)

        try:
            res = judge_mod.judge(pid, path, cfg=_cfg(), details=True,
                                  std=std, optimize=optimize)
        except ojlib.JudgeError as exc:
            raise ojlib.JudgeError(f"评测失败：{exc}")

        submission = make_submission(contest, pid, rel_path, res, now)
        submission["std"] = std
        submission["optimize"] = optimize
        contest["submissions"].append(submission)
        save_contest(contest)
        return {"submission": submission, "contest": contest_state(contest)}


def api_tag(cid, body):
    with LOCK:
        contest = load_contest(cid)
        try:
            sid = int(body.get("submission_id"))
        except (TypeError, ValueError):
            raise ojlib.JudgeError("submission_id 无效")
        reason = body.get("reason")
        if reason is not None:
            if not isinstance(reason, str) or reason not in MANUAL_REASONS:
                raise ojlib.JudgeError("原因不在可选列表里")
        for sub in contest["submissions"]:
            if sub["id"] == sid:
                sub["manual_reason"] = reason or None
                break
        else:
            raise ojlib.JudgeError("提交记录不存在")
        if contest["status"] == "finished":
            write_review(contest)
        save_contest(contest)
        return {"contest": contest_state(contest)}


def api_finish(cid):
    with LOCK:
        contest = load_contest(cid)
        if contest["status"] == "running":
            finalize(contest, time.time())
            save_contest(contest)
        return {"contest": contest_state(contest), "review": read_review(contest)}


def api_contest(cid):
    with LOCK:
        return {"contest": contest_state(load_contest(cid))}


def api_review(cid):
    with LOCK:
        contest = load_contest(cid)
        state = contest_state(contest)
        return {"path": contest.get("review_path"), "markdown": read_review(contest), "contest": state}


def api_submission(cid, sid):
    with LOCK:
        contest = load_contest(cid)
        for sub in contest["submissions"]:
            if sub["id"] == sid:
                path = contest_dir(cid) / sub["code_path"]
                code = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
                return {"submission": sub, "code": code}
        raise ojlib.JudgeError("提交记录不存在")


# ---------- 自测运行 ----------

def api_run_custom(body):
    code = body.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ojlib.JudgeError("代码为空")
    if len(code) > MAX_CODE_CHARS:
        raise ojlib.JudgeError("代码太长")
    std, optimize = compile_options(body)
    stdin_text = body.get("stdin", "")
    if stdin_text is None:
        stdin_text = ""
    if not isinstance(stdin_text, str):
        raise ojlib.JudgeError("stdin 必须是字符串")
    stdin_bytes = stdin_text.encode("utf-8")
    if len(stdin_bytes) > MAX_STDIN_BYTES:
        raise ojlib.JudgeError("自测输入太大（上限 4MB）")
    try:
        limit = float(body.get("time_limit", 2.0))
    except (TypeError, ValueError):
        raise ojlib.JudgeError("time_limit 必须是数字")
    if not (limit > 0):
        raise ojlib.JudgeError("time_limit 必须大于 0")
    limit = min(limit, 30.0)

    build = ojlib.new_build_dir()
    try:
        src = build / "custom.cpp"
        with open(src, "w", encoding="utf-8", newline="\n") as f:
            f.write(code)
        exe = build / "prog.exe"
        comp = ojlib.compile_cpp(src, exe, _cfg(), std=std, optimize=optimize)
        payload = {
            "compile": {
                "ok": comp["ok"],
                "output": ojlib.clip(comp["output"], STREAM_LIMIT),
                "warnings": ojlib.clip(comp.get("warnings") or "", STREAM_LIMIT),
                "seconds": round(comp["seconds"], 3),
                "std": std,
                "optimize": optimize,
            },
            "run": None,
        }
        if not comp["ok"]:
            return payload
        run = ojlib.run_program(exe, stdin_bytes, limit)
        stdout_text = ojlib.decode(run["stdout"])
        stderr_text = ojlib.decode(run["stderr"])
        payload["run"] = {
            "status": run["status"],
            "returncode": run["returncode"],
            "seconds": round(run["seconds"], 3),
            "peak_memory_kb": run.get("peak_memory_kb"),
            "time_limit": limit,
            "stdout": ojlib.clip(stdout_text, STREAM_LIMIT),
            "stderr": ojlib.clip(stderr_text, STREAM_LIMIT),
            "stdout_truncated": len(stdout_text) > STREAM_LIMIT,
            "stderr_truncated": len(stderr_text) > STREAM_LIMIT,
        }
        return payload
    finally:
        ojlib.remove_dir(build)


# ---------- 可视化对拍 ----------

DUIPAI_DEMO_FILES = {
    "my_code": "sum_buggy.cpp",
    "brute_code": "sum_brute.cpp",
    "gen_code": "gen_sum.py",
}


def api_duipai_demo():
    """内置示例：仓库自带的 demo-sum 演示题（自造数据，不对应任何 OJ 题目）。"""
    out = {"problem_id": "demo-sum"}
    for key, name in DUIPAI_DEMO_FILES.items():
        path = SELFTEST_DIR / name
        if not path.is_file():
            raise ojlib.JudgeError(f"缺少示例文件：{name}")
        out[key] = ojlib.read_text(path)
    return out


def _duipai_source(body, key, label):
    code = body.get(key)
    if not isinstance(code, str) or not code.strip():
        raise ojlib.JudgeError(f"{label}代码为空")
    if len(code) > MAX_CODE_CHARS:
        raise ojlib.JudgeError(f"{label}代码太长")
    return code


def _compile_payload(comp):
    return {
        "ok": comp["ok"],
        "output": ojlib.clip(comp["output"], STREAM_LIMIT),
        "warnings": ojlib.clip(comp.get("warnings") or "", STREAM_LIMIT),
        "seconds": round(comp["seconds"], 3),
    }


def _duipai_counterexample(payload, my_run, brute_run, verdict, reason,
                           iteration, seed, limit, diff, brute_lines, my_lines):
    brute_text = ojlib.decode(brute_run["stdout"])
    item = {
        "iteration": iteration,
        "seed": seed,
        "verdict": verdict,
        "reason": reason,
        "time_limit": limit,
        "input": ojlib.clip(ojlib.decode(payload), STREAM_LIMIT),
        "input_truncated": len(payload) > STREAM_LIMIT,
        "brute_output": ojlib.clip(brute_text, STREAM_LIMIT),
        "my_output": ojlib.clip(ojlib.decode(my_run["stdout"]), STREAM_LIMIT),
        "brute_stderr": ojlib.clip(ojlib.decode(brute_run["stderr"]), STREAM_LIMIT),
        "my_stderr": ojlib.clip(ojlib.decode(my_run["stderr"]), STREAM_LIMIT),
        "my_status": my_run["status"],
        "brute_status": brute_run["status"],
        "my_returncode": my_run["returncode"],
        "brute_returncode": brute_run["returncode"],
        "my_seconds": round(my_run["seconds"], 3),
        "brute_seconds": round(brute_run["seconds"], 3),
        "diff": diff,
        "diff_context": None,
        "case": None,
    }
    if diff is not None:
        ctx = judge_mod._diff_context(brute_lines, my_lines, diff["line"])
        item["diff_context"] = {
            "line": ctx["line"],
            "radius": ctx["radius"],
            "brute_context": ctx["expected_context"],
            "my_context": ctx["actual_context"],
        }
    if len(payload) <= MAX_CASE_BYTES and len(brute_run["stdout"]) <= MAX_CASE_BYTES:
        # 反例的「标准答案」就是暴力程序的输出，可以直接沉淀成回归测例
        item["case"] = {
            "input": ojlib.decode(payload),
            "output": brute_text.replace("\r\n", "\n").replace("\r", "\n"),
        }
    return item


def api_duipai_run(body):
    my_code = _duipai_source(body, "my_code", "我的程序")
    brute_code = _duipai_source(body, "brute_code", "暴力对照")
    gen_code = _duipai_source(body, "gen_code", "数据生成器")

    try:
        count = int(body.get("count", 50))
    except (TypeError, ValueError):
        raise ojlib.JudgeError("组数必须是整数")
    if not 1 <= count <= DUIPAI_MAX_COUNT:
        raise ojlib.JudgeError(f"组数必须在 1 到 {DUIPAI_MAX_COUNT} 之间")

    try:
        limit = float(body.get("time_limit", 1.0))
    except (TypeError, ValueError):
        raise ojlib.JudgeError("时限必须是数字")
    if not (limit > 0):
        raise ojlib.JudgeError("时限必须大于 0")
    limit = min(limit, DUIPAI_MAX_TL)

    try:
        seed = int(body.get("seed", 20260101))
    except (TypeError, ValueError):
        raise ojlib.JudgeError("起始种子必须是整数")

    std, optimize = compile_options(body)
    cfg = _cfg()
    result = {
        "stage": "compile",
        "count": count,
        "ran": 0,
        "passed": 0,
        "skipped": 0,
        "time_limit": limit,
        "seed": seed,
        "seconds": 0.0,
        "found": False,
        "stopped": None,
        "error": None,
        "compile": {},
        "counterexample": None,
        "rounds": [],
    }

    build = ojlib.new_build_dir()
    started = time.perf_counter()
    try:
        sources = {}
        for key, name, code in (("my", "my.cpp", my_code),
                                ("brute", "brute.cpp", brute_code),
                                ("gen", "gen.py", gen_code)):
            path = build / name
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(code)
            sources[key] = path

        exes = {}
        for key, label in (("my", "我的程序"), ("brute", "暴力对照")):
            exe = build / f"{key}.exe"
            comp = ojlib.compile_cpp(sources[key], exe, cfg, std=std, optimize=optimize)
            result["compile"][key] = _compile_payload(comp)
            if not comp["ok"]:
                result["error"] = f"{label}编译失败"
                result["seconds"] = round(time.perf_counter() - started, 3)
                return result
            exes[key] = exe

        python_exe = ojlib.resolve_tool(cfg, "python")
        result["stage"] = "run"

        for index in range(1, count + 1):
            if time.perf_counter() - started > DUIPAI_WALL_LIMIT:
                result["stopped"] = "timeout"
                break
            cur_seed = seed + index
            payload = ojlib.normalize_input_bytes(
                duipai_mod.generate(sources["gen"], python_exe, cur_seed))
            if len(payload) > MAX_CASE_BYTES:
                raise ojlib.JudgeError("生成器产生的数据超过 1MB")
            my_run = ojlib.run_program(exes["my"], payload, limit)
            brute_run = ojlib.run_program(exes["brute"], payload, limit)
            result["ran"] = index

            if brute_run["status"] == "TLE":
                result["skipped"] += 1
                result["rounds"].append({
                    "i": index, "seed": cur_seed, "verdict": "SKIP",
                    "reason": "暴力程序超时", "seconds": round(my_run["seconds"], 3)})
                continue
            if brute_run["returncode"] != 0:
                result["skipped"] += 1
                result["rounds"].append({
                    "i": index, "seed": cur_seed, "verdict": "SKIP",
                    "reason": "暴力程序运行错误", "seconds": round(my_run["seconds"], 3)})
                continue

            brute_lines = ojlib.normalize_output(ojlib.decode(brute_run["stdout"]))
            my_lines = ojlib.normalize_output(ojlib.decode(my_run["stdout"]))
            diff = None
            verdict = None
            reason = None
            if my_run["status"] == "TLE":
                verdict = "TLE"
                reason = f"我的程序超时（超过 {limit}s）"
            elif my_run["status"] == "ERROR" or my_run["returncode"] != 0:
                verdict = "RE"
                reason = f"我的程序运行错误（退出码 {my_run['returncode']}）"
            else:
                found = ojlib.first_diff(brute_lines, my_lines)
                if found is not None:
                    verdict = "WA"
                    reason = "输出不一致"
                    diff = {
                        "line": found[0],
                        "brute_line": ojlib.clip(found[1]),
                        "my_line": ojlib.clip(found[2]),
                    }

            if verdict is None:
                result["passed"] += 1
                result["rounds"].append({
                    "i": index, "seed": cur_seed, "verdict": "AC",
                    "reason": None, "seconds": round(my_run["seconds"], 3)})
                continue

            result["found"] = True
            result["rounds"].append({
                "i": index, "seed": cur_seed, "verdict": verdict,
                "reason": reason, "seconds": round(my_run["seconds"], 3)})
            result["counterexample"] = _duipai_counterexample(
                payload, my_run, brute_run, verdict, reason, index, cur_seed,
                limit, diff, brute_lines, my_lines)
            break

        result["stage"] = "done"
        result["seconds"] = round(time.perf_counter() - started, 3)
        return result
    finally:
        ojlib.remove_dir(build)


def api_add_case(pid, body):
    """把对拍抓到的反例沉淀成该题目的下一个测试点。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    data = body.get("input")
    expected = body.get("output")
    if not isinstance(data, str) or not isinstance(expected, str):
        raise ojlib.JudgeError("input / output 必须是字符串")
    if len(data.encode("utf-8")) > MAX_CASE_BYTES or len(expected.encode("utf-8")) > MAX_CASE_BYTES:
        raise ojlib.JudgeError("测例太大（上限 1MB）")
    if not data.strip() and not expected.strip():
        raise ojlib.JudgeError("输入和期望输出不能同时为空")

    def normalize(text):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return text if (text.endswith("\n") or not text) else text + "\n"

    tdir = pdir / "tests"
    with CASE_LOCK:
        tdir.mkdir(parents=True, exist_ok=True)
        numbers = [int(f.stem) for f in tdir.iterdir()
                   if f.is_file() and f.suffix == ".in" and f.stem.isdigit()]
        index = max(numbers) + 1 if numbers else 1
        while (tdir / f"{index}.in").exists() or (tdir / f"{index}.out").exists():
            index += 1
        fin, fout = tdir / f"{index}.in", tdir / f"{index}.out"
        created = []
        try:
            for path, text in ((fin, data), (fout, expected)):
                with open(path, "x", encoding="utf-8", newline="\n") as f:
                    f.write(normalize(text))
                created.append(path)
        except OSError as exc:
            for path in created:
                try:
                    path.unlink()
                except OSError:
                    pass
            raise ojlib.JudgeError(f"写入测例失败：{exc}")
        tests = len(ojlib.collect_tests(pdir))

    return {
        "problem": {
            "id": pid,
            "title": ojlib.problem_title(pdir),
            "tests": tests,
            "time_limit": judge_mod.resolve_time_limit(pdir, _cfg()),
        },
        "case": {"name": fin.name, "input": normalize(data), "output": normalize(expected)},
    }


def api_batch_add_cases(pid, body):
    """一次粘贴多组「=== IN === / === OUT ===」文本，批量创建测例文件。"""
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    groups = parse_batch_cases(body.get("text"))

    tdir = pdir / "tests"
    written = []
    created = []
    with CASE_LOCK:
        tdir.mkdir(parents=True, exist_ok=True)
        numbers = [int(f.stem) for f in tdir.iterdir()
                   if f.is_file() and f.suffix == ".in" and f.stem.isdigit()]
        index = max(numbers) + 1 if numbers else 1
        try:
            for data, expected in groups:
                while (tdir / f"{index}.in").exists() or (tdir / f"{index}.out").exists():
                    index += 1
                fin, fout = tdir / f"{index}.in", tdir / f"{index}.out"
                for path, text in ((fin, data), (fout, expected)):
                    with open(path, "x", encoding="utf-8", newline="\n") as f:
                        f.write(normalize_case_text(text))
                    written.append(path)
                created.append({
                    "name": fin.name,
                    "input": normalize_case_text(data),
                    "output": normalize_case_text(expected),
                })
                index += 1
        except OSError as exc:
            for path in written:
                try:
                    path.unlink()
                except OSError:
                    pass
            raise ojlib.JudgeError(f"写入测例失败：{exc}")
        tests = len(ojlib.collect_tests(pdir))

    return {
        "problem": {
            "id": pid,
            "title": ojlib.problem_title(pdir),
            "tests": tests,
            "time_limit": judge_mod.resolve_time_limit(pdir, _cfg()),
        },
        "cases": created,
        "created": len(created),
    }


# ---------- 单题练习 ----------

def practice_history_path():
    return PRACTICE_DIR / "history.json"


def load_practice_history():
    path = practice_history_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return data if isinstance(data, list) else []


def save_practice_history(items):
    PRACTICE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PRACTICE_DIR / "history.json.tmp"
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(practice_history_path())


def make_practice_record(sid, pid, rel_path, res, now):
    comp = res["compile"] or {}
    return {
        "id": sid,
        "problem_id": pid,
        "time": now,
        "verdict": res["verdict"],
        "passed": res["passed"],
        "total": res["total"],
        "time_limit": res["time_limit"],
        "reason": res.get("reason"),
        "peak_memory_kb": res.get("peak_memory_kb"),
        "compile_output": ojlib.clip((comp.get("output") or "").strip(), 4000),
        "compile_warnings": ojlib.clip((comp.get("warnings") or "").strip(), 4000),
        "compile_seconds": round(comp.get("seconds") or 0, 3),
        "code_path": rel_path,
        "tests": test_records(res),
    }


def api_practice_submit(body):
    pid = body.get("problem_id")
    if not isinstance(pid, str):
        raise ojlib.JudgeError("problem_id 无效")
    pdir = ojlib.problem_dir(pid)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{pid}")
    code = body.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ojlib.JudgeError("代码为空")
    if len(code) > MAX_CODE_CHARS:
        raise ojlib.JudgeError("代码太长")
    std, optimize = compile_options(body)

    with PRACTICE_LOCK:
        history = load_practice_history()
        sid = max([int(x.get("id", 0)) for x in history] or [0]) + 1
        rel_path = f"submissions/{sid:04d}_{pid}.cpp"
        path = PRACTICE_DIR / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(code)
        history.append({
            "id": sid, "problem_id": pid, "time": time.time(), "pending": True,
            "verdict": None, "passed": 0, "total": 0, "time_limit": None,
            "peak_memory_kb": None, "code_path": rel_path,
        })
        save_practice_history(history)

    try:
        res = judge_mod.judge(pid, path, cfg=_cfg(), details=True, std=std, optimize=optimize)
    except Exception:
        with PRACTICE_LOCK:
            history = load_practice_history()
            save_practice_history(
                [x for x in history if not (x.get("id") == sid and x.get("pending"))])
        raise

    record = make_practice_record(sid, pid, rel_path, res, time.time())
    record["std"] = std
    record["optimize"] = optimize
    with PRACTICE_LOCK:
        history = load_practice_history()
        for index, item in enumerate(history):
            if item.get("id") == sid and item.get("pending"):
                history[index] = record
                break
        else:
            history.append(record)
        save_practice_history(history)
    return {"submission": record}


def api_practice_history():
    with PRACTICE_LOCK:
        history = load_practice_history()
    items = []
    for item in history:
        if item.get("pending"):
            continue
        tests = item.get("tests") or []
        max_ms = round(max((t.get("seconds") or 0) for t in tests) * 1000) if tests else None
        items.append({
            "id": item["id"],
            "problem_id": item["problem_id"],
            "time": item["time"],
            "verdict": item["verdict"],
            "passed": item["passed"],
            "total": item["total"],
            "time_limit": item.get("time_limit"),
            "peak_memory_kb": item.get("peak_memory_kb"),
            "max_ms": max_ms,
        })
    items.sort(key=lambda x: x["id"], reverse=True)
    return {"history": items}


def api_practice_submission(sid):
    with PRACTICE_LOCK:
        history = load_practice_history()
    for item in history:
        if not item.get("pending") and item["id"] == sid:
            path = PRACTICE_DIR / item["code_path"]
            code = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
            return {"submission": item, "code": code}
    raise ojlib.JudgeError("练习提交记录不存在")


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "oj-local-judge"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if VERBOSE:
            sys.stderr.write(f"[{self.address_string()}] {fmt % args}\n")

    def send_bytes(self, data, ctype, status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_bytes(data, "application/json; charset=utf-8", status)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ojlib.JudgeError("Content-Length 无效")
        if length <= 0:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            raise ojlib.JudgeError("请求体不是合法的 JSON")
        if not isinstance(data, dict):
            raise ojlib.JudgeError("请求体必须是 JSON 对象")
        return data

    def send_static(self, path):
        rel = "index.html" if path in ("", "/") else unquote(path.lstrip("/"))
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            return self.send_error(404, "Not Found")
        if not target.is_file():
            return self.send_error(404, "Not Found")
        self.send_bytes(target.read_bytes(), MIME.get(target.suffix.lower(), "application/octet-stream"))

    def dispatch(self, routes, body=None):
        path = urlparse(self.path).path
        try:
            for method, pattern, handler in routes:
                if method != self.command:
                    continue
                match = pattern.fullmatch(path)
                if match:
                    args = [unquote(g) for g in match.groups()]
                    if body is not None:
                        args.append(body)
                    return self.send_json(handler(*args))
            if self.command == "GET":
                return self.send_static(path)
            self.send_json({"error": "接口不存在"}, 404)
        except ojlib.JudgeError as exc:
            self.send_json({"error": str(exc)}, 400)
        except Exception as exc:
            traceback.print_exc()
            self.send_json({"error": f"服务器内部错误：{exc}"}, 500)

    def do_GET(self):
        self.dispatch(GET_ROUTES)

    def do_POST(self):
        try:
            body = self.read_json()
        except ojlib.JudgeError as exc:
            return self.send_json({"error": str(exc)}, 400)
        self.dispatch(POST_ROUTES, body)

    def do_PUT(self):
        try:
            body = self.read_json()
        except ojlib.JudgeError as exc:
            return self.send_json({"error": str(exc)}, 400)
        self.dispatch(PUT_ROUTES, body)

    def do_DELETE(self):
        self.dispatch(DELETE_ROUTES)


GET_ROUTES = [
    ("GET", re.compile(r"/api/problems"), lambda: api_problems()),
    ("GET", re.compile(r"/api/problems/([^/]+)/statement"), api_statement),
    ("GET", re.compile(r"/api/problems/([^/]+)/samples"), api_samples),
    ("GET", re.compile(r"/api/problems/([^/]+)/cases"), api_cases),
    ("GET", re.compile(r"/api/problems/([^/]+)/cases/([^/]+)"), api_case),
    ("GET", re.compile(r"/api/contests"), lambda: api_contests()),
    ("GET", re.compile(r"/api/contests/([^/]+)/review"), api_review),
    ("GET", re.compile(r"/api/contests/([^/]+)/submissions/(\d+)"),
     lambda cid, sid: api_submission(cid, int(sid))),
    ("GET", re.compile(r"/api/contests/([^/]+)"), api_contest),
    ("GET", re.compile(r"/api/practice/history"), lambda: api_practice_history()),
    ("GET", re.compile(r"/api/practice/submissions/(\d+)"),
     lambda sid: api_practice_submission(int(sid))),
    ("GET", re.compile(r"/api/duipai/demo"), lambda: api_duipai_demo()),
]

POST_ROUTES = [
    ("POST", re.compile(r"/api/contests"), lambda body: api_create_contest(body)),
    ("POST", re.compile(r"/api/contests/([^/]+)/submit"), api_submit),
    ("POST", re.compile(r"/api/contests/([^/]+)/tag"), api_tag),
    ("POST", re.compile(r"/api/contests/([^/]+)/finish"), lambda cid, body: api_finish(cid)),
    ("POST", re.compile(r"/api/problems"), lambda body: api_create_problem(body)),
    ("POST", re.compile(r"/api/problems/([^/]+)/add_case"), api_add_case),
    ("POST", re.compile(r"/api/problems/([^/]+)/cases/batch"), api_batch_add_cases),
    ("POST", re.compile(r"/api/run_custom"), lambda body: api_run_custom(body)),
    ("POST", re.compile(r"/api/practice/submit"), lambda body: api_practice_submit(body)),
    ("POST", re.compile(r"/api/duipai/run"), lambda body: api_duipai_run(body)),
]

PUT_ROUTES = [
    ("PUT", re.compile(r"/api/problems/([^/]+)/statement"), api_update_statement),
    ("PUT", re.compile(r"/api/problems/([^/]+)/cases/([^/]+)"), api_update_case),
]

DELETE_ROUTES = [
    ("DELETE", re.compile(r"/api/problems/([^/]+)/cases/([^/]+)"), api_delete_case),
    ("DELETE", re.compile(r"/api/problems/([^/]+)"), api_delete_problem),
]


def main(argv=None):
    global CFG, VERBOSE
    ojlib.setup_console()
    parser = argparse.ArgumentParser(description="本地刷题 / 机试工作台（本地网页）")
    parser.add_argument("--port", type=int, default=8095)
    parser.add_argument("--host", default="127.0.0.1", help="默认只监听本机")
    parser.add_argument("--verbose", action="store_true", help="打印访问日志")
    args = parser.parse_args(argv)

    VERBOSE = args.verbose
    CFG = ojlib.load_config()
    CONTESTS_DIR.mkdir(parents=True, exist_ok=True)
    if not (WEB_DIR / "index.html").is_file():
        print(f"错误：缺少前端文件 {WEB_DIR / 'index.html'}", file=sys.stderr)
        return 2

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"本地刷题工作台已启动：http://{args.host}:{args.port}/")
    print("按 Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
