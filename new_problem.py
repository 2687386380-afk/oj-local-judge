# -*- coding: utf-8 -*-
"""new_problem.py <题号> —— 生成空题目模板：statement.md + tests/"""
from __future__ import annotations

import sys

import ojlib

TEMPLATE = """# {pid}

（把题面粘贴到这里，替换本段文字）

## 输入格式

## 输出格式

## 数据范围
"""


def main(argv=None):
    ojlib.setup_console()
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("用法：python new_problem.py <题号>", file=sys.stderr)
        return 2
    pid = args[0]
    try:
        pdir = ojlib.problem_dir(pid)
    except ojlib.JudgeError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if pdir.exists():
        print(f"错误：{pdir} 已存在，不会覆盖。", file=sys.stderr)
        return 2

    (pdir / "tests").mkdir(parents=True)
    with open(pdir / "statement.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(TEMPLATE.format(pid=pid))

    print(f"已创建题目：{pdir}")
    print("接下来：")
    print(f"  1. 把题面粘贴到 {pdir / 'statement.md'}")
    print(f"  2. 把测例放进 {pdir / 'tests'}，命名为 1.in / 1.out、2.in / 2.out ……")
    print("  3. 需要单独设置时限时，在题目目录下建 meta.json：{\"time_limit\": 2.0}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
