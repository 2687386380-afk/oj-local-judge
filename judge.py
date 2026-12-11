# -*- coding: utf-8 -*-
"""judge.py <题号> <cpp文件> —— 编译并逐个测例评测。

判定：AC / WA / TLE / RE / CE。全部测例 AC 才算这题得分。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import ojlib

FIXED_REASON = {"TLE": "超时", "RE": "运行错误", "CE": "编译错误"}

PREVIEW_CHARS = 2000   # 单段预览上限（输入/期望/实际）
DIFF_CONTEXT = 2       # Diff 上下文行数（前后各几行）
DIFF_LINE_CHARS = 500  # Diff 单行内容上限


def _preview(text):
    return ojlib.clip(text, PREVIEW_CHARS)


def _diff_context(expected_lines, actual_lines, line, radius=DIFF_CONTEXT):
    """首个差异行的前后文，供前端并排展示。缺失的行 text 为 None。"""
    def block(lines):
        rows = []
        for n in range(max(1, line - radius), line + radius + 1):
            text = lines[n - 1] if n <= len(lines) else None
            rows.append({"n": n, "text": ojlib.clip(text, DIFF_LINE_CHARS)})
        return rows

    return {
        "line": line,
        "radius": radius,
        "expected_context": block(expected_lines),
        "actual_context": block(actual_lines),
    }


def resolve_time_limit(pdir, cfg, override=None):
    if override is not None:
        return float(override)
    meta = pdir / "meta.json"
    if meta.exists():
        try:
            data = json.loads(ojlib.read_text(meta))
        except Exception as exc:
            raise ojlib.JudgeError(f"{meta} 解析失败：{exc}")
        if isinstance(data, dict) and "time_limit" in data:
            return float(data["time_limit"])
    return float(cfg.get("time_limit", 1.0))


def judge(problem_id, cpp_path, time_limit=None, cfg=None, details=False,
          std=None, optimize=None):
    cfg = cfg or ojlib.load_config()
    pdir = ojlib.problem_dir(problem_id)
    if not pdir.is_dir():
        raise ojlib.JudgeError(f"题目不存在：{problem_id}（期望目录 {pdir}）")
    cpp = Path(cpp_path)
    if not cpp.is_file():
        raise ojlib.JudgeError(f"找不到源文件：{cpp}")
    limit = resolve_time_limit(pdir, cfg, time_limit)
    cases = ojlib.collect_tests(pdir)

    result = {
        "problem_id": problem_id,
        "cpp": str(cpp),
        "time_limit": limit,
        "total": len(cases),
        "passed": 0,
        "verdict": "CE",
        "score": 0,
        "reason": None,
        "compile": None,
        "peak_memory_kb": None,
        "tests": [],
    }

    build = ojlib.new_build_dir()
    try:
        exe = build / "prog.exe"
        comp = ojlib.compile_cpp(cpp, exe, cfg, std=std, optimize=optimize)
        result["compile"] = {
            "ok": comp["ok"],
            "output": comp["output"],
            "warnings": comp.get("warnings", ""),
            "seconds": comp["seconds"],
        }
        if not comp["ok"]:
            result["reason"] = FIXED_REASON["CE"]
            return result

        for fin, fout in cases:
            data = ojlib.normalize_input_bytes(fin.read_bytes())
            run = ojlib.run_program(exe, data, limit)
            expected = ojlib.normalize_output(ojlib.read_text(fout))
            record = {
                "name": fin.name,
                "verdict": "AC",
                "seconds": run["seconds"],
                "peak_memory_kb": run.get("peak_memory_kb"),
            }
            if details:
                record["input_preview"] = _preview(ojlib.decode(data))
                record["expected_preview"] = _preview("\n".join(expected))

            if run["status"] == "TLE":
                record["verdict"] = "TLE"
                if details:
                    record["actual_preview"] = _preview(ojlib.decode(run["stdout"]))
            elif run["status"] == "ERROR":
                record["verdict"] = "RE"
                record["returncode"] = None
                record["stderr"] = ojlib.clip(ojlib.decode(run["stderr"]), 500)
                if details:
                    record["actual_preview"] = _preview(ojlib.decode(run["stdout"]))
            elif run["returncode"] != 0:
                record["verdict"] = "RE"
                record["returncode"] = run["returncode"]
                record["stderr"] = ojlib.clip(ojlib.decode(run["stderr"]), 500)
                if details:
                    record["actual_preview"] = _preview(ojlib.decode(run["stdout"]))
            else:
                actual = ojlib.normalize_output(ojlib.decode(run["stdout"]))
                if details:
                    record["actual_preview"] = _preview("\n".join(actual))
                diff = ojlib.first_diff(expected, actual)
                if diff is None:
                    result["passed"] += 1
                else:
                    record["verdict"] = "WA"
                    record["line"] = diff[0]
                    record["expected"] = ojlib.clip(diff[1])
                    record["actual"] = ojlib.clip(diff[2])
                    record["reason"] = ojlib.classify_wa(expected, actual, diff)
                    if details:
                        record["diff"] = _diff_context(expected, actual, diff[0])

            result["tests"].append(record)

        peaks = [t["peak_memory_kb"] for t in result["tests"] if t.get("peak_memory_kb")]
        result["peak_memory_kb"] = max(peaks) if peaks else None

        failed = [t for t in result["tests"] if t["verdict"] != "AC"]
        if not failed:
            result["verdict"] = "AC"
            result["score"] = 100
        else:
            first = failed[0]
            result["verdict"] = first["verdict"]
            result["reason"] = first.get("reason") or FIXED_REASON.get(first["verdict"])
        return result
    finally:
        ojlib.remove_dir(build)


# ---------- 命令行输出 ----------

def _show_line(value):
    if value is None:
        return "（缺少该行）"
    if value == "":
        return "（空行）"
    return value


def _indent(text, prefix="    "):
    return "\n".join(prefix + line for line in text.rstrip().splitlines())


def _fmt_memory(kb):
    return "—" if kb is None else f"{kb}KB"


def print_report(res, show_input=False):
    print(f"题目：{res['problem_id']}    时间限制：{res['time_limit']}s    测例：{res['total']} 个")
    comp = res["compile"]
    if not comp["ok"]:
        print("编译：失败")
        print(_indent(comp["output"].rstrip() or "（g++ 没有输出）"))
        print("\n结果：CE（得分 0）")
        return
    print(f"编译：成功（{comp['seconds']:.2f}s）")
    warnings = (comp.get("warnings") or comp.get("output") or "").strip()
    if warnings:
        print("编译警告：")
        print(_indent(warnings))

    pdir = ojlib.problem_dir(res["problem_id"])
    for index, test in enumerate(res["tests"], 1):
        print(f"[{index}] {test['name']:<12} {test['verdict']:<3} "
              f"{test['seconds'] * 1000:>6.0f}ms  {_fmt_memory(test.get('peak_memory_kb')):>8}")
        if test["verdict"] == "WA":
            print(f"      第 {test['line']} 行不一致")
            print(f"      期望：{_show_line(test['expected'])}")
            print(f"      实际：{_show_line(test['actual'])}")
        elif test["verdict"] == "RE":
            print(f"      退出码：{test.get('returncode')}")
            if test.get("stderr"):
                print(f"      stderr：{test['stderr']}")
        elif test["verdict"] == "TLE":
            print(f"      超过时间限制 {res['time_limit']}s")
        if show_input and test["verdict"] != "AC":
            print("      输入：")
            print(_indent(ojlib.clip(ojlib.read_text(pdir / "tests" / test["name"]), 2000), "      | "))

    print()
    peak = res.get("peak_memory_kb")
    peak_text = f"，峰值内存 {peak}KB" if peak is not None else ""
    print(f"结果：{res['verdict']}（通过 {res['passed']}/{res['total']}，得分 {res['score']}{peak_text}）")


def main(argv=None):
    ojlib.setup_console()
    parser = argparse.ArgumentParser(description="本地 C++ 评测：逐测例给出 AC/WA/TLE/RE/CE")
    parser.add_argument("problem", help="题号，对应 problems/<题号>/")
    parser.add_argument("cpp", help="要评测的 C++ 源文件")
    parser.add_argument("--tl", type=float, default=None, help="时间限制（秒），默认取 config.json")
    parser.add_argument("--std", choices=ojlib.ALLOWED_CPP_STANDARDS, default=None,
                        help="C++ 标准，默认 c++17")
    parser.add_argument("--no-o2", action="store_true", help="关掉 -O2 优化（默认开）")
    parser.add_argument("--json", action="store_true", help="输出 JSON，便于脚本处理")
    parser.add_argument("--show-input", action="store_true", help="失败时打印该测例输入")
    args = parser.parse_args(argv)

    try:
        res = judge(args.problem, args.cpp, args.tl,
                    std=args.std, optimize=not args.no_o2)
    except ojlib.JudgeError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print_report(res, show_input=args.show_input)
    return 0 if res["verdict"] == "AC" else 1


if __name__ == "__main__":
    sys.exit(main())
