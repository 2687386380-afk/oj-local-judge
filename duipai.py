# -*- coding: utf-8 -*-
"""duipai.py <我的cpp> <暴力cpp> <数据生成器py> [次数] —— 对拍。

数据生成器把一组输入打印到标准输出；每次运行会收到一个随机种子作为 argv[1]，
生成器可以用它保证可复现，也可以忽略它。
找到第一组不一致的数据就停下，并把输入、两份输出、stderr 保存到 duipai_out/。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import ojlib

OUT_DIR = ojlib.ROOT / "duipai_out"
GEN_TIMEOUT = 30.0


def generate(gen_py, python_exe, seed):
    try:
        proc = subprocess.run(
            [python_exe, str(gen_py), str(seed)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=GEN_TIMEOUT,
        )
    except Exception as exc:
        raise ojlib.JudgeError(f"数据生成器运行失败：{exc}")
    if proc.returncode != 0:
        raise ojlib.JudgeError(
            f"数据生成器退出码 {proc.returncode}：\n{ojlib.decode(proc.stderr).rstrip()}"
        )
    return proc.stdout


def save_failure(payload, my_run, brute_run, diff, seed, iteration, limit, paths):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = OUT_DIR / f"fail_{stamp}"
    suffix = 1
    while folder.exists():
        suffix += 1
        folder = OUT_DIR / f"fail_{stamp}-{suffix}"
    folder.mkdir(parents=True)

    (folder / "input.txt").write_bytes(payload)
    (folder / "my.out").write_bytes(my_run["stdout"])
    (folder / "brute.out").write_bytes(brute_run["stdout"])
    (folder / "my.stderr").write_bytes(my_run["stderr"])
    (folder / "brute.stderr").write_bytes(brute_run["stderr"])

    info = {
        "reason": diff["reason"],
        "iteration": iteration,
        "seed": seed,
        "time_limit": limit,
        "my_cpp": str(paths["my"]),
        "brute_cpp": str(paths["brute"]),
        "generator": str(paths["gen"]),
        "my_status": my_run["status"],
        "my_returncode": my_run["returncode"],
        "brute_status": brute_run["status"],
        "brute_returncode": brute_run["returncode"],
        "line": diff.get("line"),
        "brute_line": ojlib.clip(diff.get("brute_line")),
        "my_line": ojlib.clip(diff.get("my_line")),
    }
    (folder / "info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return folder, info


def main(argv=None):
    ojlib.setup_console()
    parser = argparse.ArgumentParser(description="对拍：我的程序 vs 暴力程序")
    parser.add_argument("my_cpp", help="我的解法")
    parser.add_argument("brute_cpp", help="暴力/正确解法")
    parser.add_argument("gen_py", help="数据生成器（把输入打印到标准输出）")
    parser.add_argument("count", nargs="?", type=int, default=100, help="对拍次数，默认 100")
    parser.add_argument("--tl", type=float, default=None, help="单次运行时间限制（秒）")
    parser.add_argument("--seed", type=int, default=20260101, help="起始随机种子")
    parser.add_argument("--quiet", action="store_true", help="只在出错时输出")
    args = parser.parse_args(argv)

    if args.count < 1:
        print("错误：次数必须 >= 1", file=sys.stderr)
        return 2

    cfg = ojlib.load_config()
    limit = float(args.tl) if args.tl is not None else float(cfg.get("time_limit", 1.0))
    paths = {
        "my": Path(args.my_cpp),
        "brute": Path(args.brute_cpp),
        "gen": Path(args.gen_py),
    }
    for key, path in paths.items():
        if not path.is_file():
            print(f"错误：找不到文件 {path}", file=sys.stderr)
            return 2

    build = ojlib.new_build_dir()
    try:
        python_exe = ojlib.resolve_tool(cfg, "python")
        my_exe, brute_exe = build / "my.exe", build / "brute.exe"
        for label, src, exe in (("我的程序", paths["my"], my_exe), ("暴力程序", paths["brute"], brute_exe)):
            comp = ojlib.compile_cpp(src, exe, cfg)
            if not comp["ok"]:
                print(f"编译 {label} 失败：\n{comp['output'].rstrip()}", file=sys.stderr)
                return 2
            if not args.quiet:
                print(f"编译 {label}：成功（{comp['seconds']:.2f}s）")

        skipped = 0
        for i in range(1, args.count + 1):
            seed = args.seed + i
            payload = ojlib.normalize_input_bytes(generate(paths["gen"], python_exe, seed))
            my_run = ojlib.run_program(my_exe, payload, limit)
            brute_run = ojlib.run_program(brute_exe, payload, limit)

            diff = None
            if brute_run["status"] == "TLE":
                skipped += 1
                if not args.quiet:
                    print(f"[{i}/{args.count}] 暴力程序超时，跳过这组数据")
                continue
            if brute_run["returncode"] != 0:
                skipped += 1
                if not args.quiet:
                    print(f"[{i}/{args.count}] 暴力程序运行错误（退出码 {brute_run['returncode']}），跳过这组数据")
                continue
            if my_run["status"] == "TLE":
                diff = {"reason": f"我的程序超时（超过 {limit}s）"}
            elif my_run["returncode"] != 0:
                diff = {"reason": f"我的程序运行错误（退出码 {my_run['returncode']}）"}
            else:
                brute_lines = ojlib.normalize_output(ojlib.decode(brute_run["stdout"]))
                my_lines = ojlib.normalize_output(ojlib.decode(my_run["stdout"]))
                found = ojlib.first_diff(brute_lines, my_lines)
                if found is not None:
                    diff = {
                        "reason": "输出不一致",
                        "line": found[0],
                        "brute_line": found[1],
                        "my_line": found[2],
                    }

            if diff is None:
                if not args.quiet:
                    print(f"[{i}/{args.count}] 一致（{my_run['seconds']:.3f}s）")
                continue

            folder, info = save_failure(payload, my_run, brute_run, diff, seed, i, limit, paths)
            print(f"[{i}/{args.count}] 发现不一致：{diff['reason']}")
            if diff.get("line"):
                print(f"  第 {diff['line']} 行")
                print(f"  暴力输出：{ojlib.clip(diff['brute_line']) or '（空）'}")
                print(f"  我的输出：{ojlib.clip(diff['my_line']) or '（空）'}")
            print(f"  输入：{ojlib.clip(ojlib.decode(payload).strip(), 120)}")
            print(f"  已保存到：{folder}")
            print("    input.txt / my.out / brute.out / my.stderr / brute.stderr / info.json")
            return 1

        print(f"\n全部 {args.count} 组数据一致（跳过 {skipped} 组）。")
        return 0
    except ojlib.JudgeError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    finally:
        ojlib.remove_dir(build)


if __name__ == "__main__":
    sys.exit(main())
