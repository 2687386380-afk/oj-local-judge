# -*- coding: utf-8 -*-
r"""竞品对标升级项的测试：编译选项白名单 / 批量导入测例 / 提交代码行级 Diff。

约定与 tests/test_server_api.py 一致：
  * problems/ 复制到临时目录，ojlib.PROBLEMS_DIR / BUILD_DIR、
    server.CONTESTS_DIR / PRACTICE_DIR 全部指过去；config.json 只读加载。
  * HTTP 服务监听 127.0.0.1:0（随机空闲端口），测试结束 shutdown + server_close。
  * 只用仓库自带的 demo-apb / demo-sum 演示题和临时题目，不对应任何真实 OJ 题目，
    也不写入任何题解。
  * 前端 Diff 的算法与纯 DOM 渲染用无头 Chrome 真跑 web/app.js，
    找不到浏览器时相关用例自动 skip，静态契约用例照常执行。

运行：
    C:\msys64\ucrt64\bin\python.exe -W error::ResourceWarning -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ojlib  # noqa: E402
import server  # noqa: E402
from test_editor_paste_format import find_browser  # noqa: E402
from test_frontend_render import js_skeleton, strip_js_comments, unbalanced  # noqa: E402

WEB = ROOT / "web"
APP_JS = WEB / "app.js"
INDEX_HTML = WEB / "index.html"
STYLE_CSS = WEB / "style.css"
AUDIT_DOC = ROOT / "docs" / "COMPETITIVE_AUDIT.md"
README = ROOT / "README.md"

BROWSER = find_browser()

AC_CODE = (
    "#include <cstdio>\n"
    "int main() {\n"
    "    long long a, b;\n"
    "    scanf(\"%lld %lld\", &a, &b);\n"
    "    printf(\"%lld\\n\", a + b);\n"
    "    return 0;\n"
    "}\n"
)

# consteval 是 C++20 关键字：-std=c++17 下必然编译失败，-std=c++20 下才能通过
CXX20_ONLY_CODE = (
    "#include <cstdio>\n"
    "consteval int twice(int v) { return v * 2; }\n"
    "int main() {\n"
    "    printf(\"%d\\n\", twice(21));\n"
    "    return 0;\n"
    "}\n"
)


def plain(text):
    """Windows 下被测程序输出的是 CRLF，比对前统一成 LF。"""
    return (text or "").replace("\r\n", "\n")


# --------------------------------------------------------------------------
# 无头 Chrome：真跑 web/app.js 里的 Diff 算法与纯 DOM 渲染
# --------------------------------------------------------------------------

DIFF_HARNESS = """<!doctype html><meta charset="utf-8">
<div id="box"></div>
<pre id="out"></pre>
<script src="__APP_JS__"></script>
<script>
const R = {};
const types = (rows) => rows.map((r) => r.type).join(',');
try {
  R.identical = types(diffLines('a\\nb\\nc', 'a\\nb\\nc'));
  R.addMiddle = JSON.stringify(diffLines('a\\nb', 'a\\nX\\nb'));
  R.delMiddle = JSON.stringify(diffLines('a\\nX\\nb', 'a\\nb'));
  R.replace = types(diffLines('a\\nb\\nc', 'a\\nB\\nc'));
  R.replaceStats = JSON.stringify(diffStats(diffLines('a\\nb\\nc', 'a\\nB\\nc')));
  R.crlf = types(diffLines('a\\r\\nb', 'a\\nb'));
  R.trailingNewline = types(diffLines('a\\n', 'a'));
  R.emptyOld = JSON.stringify(diffLines('', 'a'));
  R.emptyBoth = types(diffLines('', ''));
  R.nullSafe = types(diffLines(null, undefined));

  const bigA = Array.from({ length: 2100 }, (_, i) => 'a' + i).join('\\n');
  const bigB = Array.from({ length: 2100 }, (_, i) => 'b' + i).join('\\n');
  const bigRows = diffLines(bigA, bigB);
  R.bigRows = bigRows.length;
  R.bigFirst = bigRows[0].type;
  R.bigLast = bigRows[bigRows.length - 1].type;

  const base = Array.from({ length: 60 }, (_, i) => 'l' + i).join('\\n');
  const two = base.replace('l5', 'X5').replace('l50', 'X50');
  const focus = diffFocusRows(diffLines(base, two), 3);
  R.focusGap = focus.map((r) => r.type + (r.skipped != null ? ':' + r.skipped : '')).join(',');
  R.focusCount = focus.length;

  const view = buildCodeDiffView({
    oldText: 'int a;\\nint b;\\n',
    newText: 'int a;\\nint c;\\nint b;\\n',
    oldTitle: '提交 #1',
    newTitle: '当前编辑器',
  });
  document.getElementById('box').append(view);
  R.head = view.querySelector('.code-diff-head').textContent;
  R.stat = view.querySelector('.code-diff-stat').textContent;
  R.rows = [...view.querySelectorAll('tbody tr')].map(
    (tr) => tr.className + '|' + tr.children[2].textContent + '|' + tr.children[3].textContent);
  R.headers = [...view.querySelectorAll('thead th')].map((th) => th.textContent);

  const longOld = Array.from({ length: 30 }, (_, i) => 'l' + i).join('\\n');
  const longNew = longOld.replace('l15', 'X15');
  const v2 = buildCodeDiffView({ oldText: longOld, newText: longNew });
  const before = v2.querySelectorAll('tbody tr').length;
  v2.querySelector('.code-diff-toggle').click();
  const after = v2.querySelectorAll('tbody tr').length;
  R.toggle = [before, after];
  R.toggleLabel = v2.querySelector('.code-diff-toggle').textContent;

  const evil = 'cout << "<img src=x onerror=alert(1)>";\\n';
  const v3 = buildCodeDiffView({ oldText: '', newText: evil });
  const cell = v3.querySelector('tbody tr.add td.src');
  R.xssChildren = cell.children.length;
  R.xssText = cell.textContent;
  R.xssImgs = v3.querySelectorAll('img').length;

  const v4 = buildCodeDiffView({ oldText: 'a', newText: 'a' });
  R.sameRows = v4.querySelectorAll('tbody tr').length;
  R.sameText = v4.querySelector('.code-diff-body').textContent;

  const v5 = buildCodeDiffView({ oldText: 'a', newText: 'b', onlyChanges: false });
  R.fullLabel = v5.querySelector('.code-diff-toggle').textContent;
} catch (err) { R.error = String(err && err.stack || err); }
document.getElementById('out').textContent = encodeURIComponent(JSON.stringify(R));
</script>
"""


class CompetitiveUpgradeApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="oj-upgrade-api-"))
        (cls.tmp / "problems").mkdir()
        shutil.copytree(ROOT / "problems" / "demo-apb", cls.tmp / "problems" / "demo-apb")
        shutil.copytree(ROOT / "problems" / "demo-sum", cls.tmp / "problems" / "demo-sum")

        cls.patches = [
            mock.patch.object(ojlib, "PROBLEMS_DIR", cls.tmp / "problems"),
            mock.patch.object(ojlib, "BUILD_DIR", cls.tmp / "build"),
            mock.patch.object(server, "CONTESTS_DIR", cls.tmp / "contests"),
            mock.patch.object(server, "PRACTICE_DIR", cls.tmp / "practice"),
            mock.patch.object(server, "CFG", ojlib.load_config()),
        ]
        for patch in cls.patches:
            patch.start()

        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=30)
        for patch in reversed(cls.patches):
            patch.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def api(self, method, path, body=None, want=200):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                status = resp.status
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            try:
                status = exc.code
                raw = exc.read()
            finally:
                exc.close()
        self.assertEqual(status, want, f"{method} {path} -> {status}: {raw[:300]!r}")
        return json.loads(raw.decode("utf-8"))

    def make_problem(self, pid, samples=None):
        return self.api("POST", "/api/problems", {
            "id": pid,
            "statement": f"# {pid}\n\n仅用于测试的临时题目。\n",
            "samples": samples if samples is not None else [{"input": "1 2\n", "output": "3\n"}],
        })["problem"]

    # ---------- ① 编译选项白名单 ----------

    def test_01_compile_option_whitelist_rejects_injection(self):
        # 库层：白名单外的 std 一律拒绝，绝不拼进 g++ 命令行
        for bad in ("c++17; calc", "c++17 && calc", "c++17 -o x", "c++23", "C++17",
                    "", " c++17", 17, b"c++17", ["c++17"], {"std": "c++17"}, object()):
            with self.assertRaises(ojlib.JudgeError, msg=f"std={bad!r} 必须被拒绝"):
                ojlib.normalize_compile_options(bad)
        for bad in ("false", "true", "0", "1", 0, 1, [], object()):
            with self.assertRaises(ojlib.JudgeError, msg=f"optimize={bad!r} 必须被拒绝"):
                ojlib.normalize_compile_options("c++17", bad)

        # 白名单内的值原样通过；不传时保持现有默认行为
        self.assertEqual(ojlib.normalize_compile_options(), ("c++17", True))
        self.assertEqual(ojlib.normalize_compile_options("c++20"), ("c++20", True))
        self.assertEqual(ojlib.normalize_compile_options("c++17", False), ("c++17", False))
        self.assertEqual(ojlib.ALLOWED_CPP_STANDARDS, ("c++17", "c++20"))

        # HTTP 层：非法值一律 400，且不会真的去编译
        for bad in ("c++17; calc", "c++17 | calc", "c++17 -o x", "c++23", "c++17\0", 17):
            resp = self.api("POST", "/api/run_custom",
                            {"code": AC_CODE, "std": bad}, want=400)
            self.assertIn("不支持的 C++ 标准", resp["error"])
        for bad in ("false", "true", 0, 1, "yes"):
            resp = self.api("POST", "/api/run_custom",
                            {"code": AC_CODE, "optimize": bad}, want=400)
            self.assertIn("optimize", resp["error"])

        # 提交评测 / 对拍接口同样走白名单
        self.api("POST", "/api/practice/submit",
                 {"problem_id": "demo-apb", "code": AC_CODE, "std": "c++17; calc"}, want=400)
        demo = self.api("GET", "/api/duipai/demo")
        self.api("POST", "/api/duipai/run", {
            "my_code": demo["my_code"], "brute_code": demo["brute_code"],
            "gen_code": demo["gen_code"], "count": 2, "std": "c++17; calc"}, want=400)

        # compile_cpp 本身也拒绝非法值（不会启动 g++）
        src = self.tmp / "inject.cpp"
        src.write_text(AC_CODE, encoding="utf-8")
        with self.assertRaises(ojlib.JudgeError):
            ojlib.compile_cpp(src, self.tmp / "inject.exe", ojlib.load_config(),
                              std="c++17; calc")

    def test_02_compile_option_takes_effect(self):
        # C++20 专属语法：c++17 编译失败，c++20 编译通过并能跑
        failed = self.api("POST", "/api/run_custom", {"code": CXX20_ONLY_CODE, "std": "c++17"})
        self.assertFalse(failed["compile"]["ok"])
        self.assertIn("consteval", failed["compile"]["output"])
        self.assertIsNone(failed["run"])

        ok = self.api("POST", "/api/run_custom", {"code": CXX20_ONLY_CODE, "std": "c++20"})
        self.assertTrue(ok["compile"]["ok"])
        self.assertEqual(ok["compile"]["std"], "c++20")
        self.assertTrue(ok["compile"]["optimize"])
        self.assertEqual(plain(ok["run"]["stdout"]).strip(), "42")

        # 关掉 -O2 同样能跑，结果不变
        no_opt = self.api("POST", "/api/run_custom",
                          {"code": AC_CODE, "stdin": "1 2\n", "optimize": False})
        self.assertTrue(no_opt["compile"]["ok"])
        self.assertFalse(no_opt["compile"]["optimize"])
        self.assertEqual(plain(no_opt["run"]["stdout"]).strip(), "3")

        # 不传参数 = 现有行为（c++17 + -O2），完全向后兼容
        default = self.api("POST", "/api/run_custom", {"code": AC_CODE, "stdin": "1 2\n"})
        self.assertEqual(default["compile"]["std"], "c++17")
        self.assertTrue(default["compile"]["optimize"])
        self.assertEqual(plain(default["run"]["stdout"]).strip(), "3")

    def test_03_compile_command_reflects_options(self):
        src = self.tmp / "flags.cpp"
        src.write_text(AC_CODE, encoding="utf-8")
        cfg = ojlib.load_config()

        comp = ojlib.compile_cpp(src, self.tmp / "flags.exe", cfg, std="c++20", optimize=False)
        self.assertTrue(comp["ok"], comp["output"])
        self.assertIn("-std=c++20", comp["command"])
        self.assertNotIn("-O2", comp["command"])

        comp = ojlib.compile_cpp(src, self.tmp / "flags2.exe", cfg)
        self.assertTrue(comp["ok"], comp["output"])
        self.assertIn("-std=c++17", comp["command"])
        self.assertIn("-O2", comp["command"])

        # 练习提交把编译选项记进历史，评测结果不受影响
        sub = self.api("POST", "/api/practice/submit", {
            "problem_id": "demo-apb", "code": AC_CODE, "std": "c++20", "optimize": False})
        self.assertEqual(sub["submission"]["verdict"], "AC")
        self.assertEqual(sub["submission"]["std"], "c++20")
        self.assertFalse(sub["submission"]["optimize"])

    # ---------- ② 批量导入测例 ----------

    def test_04_batch_import_creates_multiple_cases(self):
        self.make_problem("batch-ok")
        text = (
            "=== IN ===\n1 2\n=== OUT ===\n3\n"
            "\n"
            "=== IN ===\n5 7\n=== OUT ===\n12\n"
            "=== in ===\n0 0\n=== out ===\n0\n"
        )
        data = self.api("POST", "/api/problems/batch-ok/cases/batch", {"text": text})
        self.assertEqual(data["created"], 3)
        self.assertEqual([c["name"] for c in data["cases"]], ["2.in", "3.in", "4.in"])
        self.assertEqual(data["problem"]["tests"], 4)

        tdir = self.tmp / "problems" / "batch-ok" / "tests"
        self.assertEqual((tdir / "2.in").read_text(encoding="utf-8"), "1 2\n")
        self.assertEqual((tdir / "2.out").read_text(encoding="utf-8"), "3\n")
        self.assertEqual((tdir / "3.in").read_text(encoding="utf-8"), "5 7\n")
        self.assertEqual((tdir / "3.out").read_text(encoding="utf-8"), "12\n")
        self.assertEqual((tdir / "4.in").read_text(encoding="utf-8"), "0 0\n")
        self.assertEqual((tdir / "4.out").read_text(encoding="utf-8"), "0\n")
        for name in ("2.in", "3.in", "4.in"):
            self.assertNotIn(b"\r", (tdir / name).read_bytes())

        # 导入的测例立刻能被评测机读到
        sub = self.api("POST", "/api/practice/submit",
                       {"problem_id": "batch-ok", "code": AC_CODE})["submission"]
        self.assertEqual(sub["total"], 4)
        self.assertEqual(sub["verdict"], "AC")

        # 再导入一次，接着现有编号往后排
        again = self.api("POST", "/api/problems/batch-ok/cases/batch",
                         {"text": "=== IN ===\n9 9\n=== OUT ===\n18\n"})
        self.assertEqual([c["name"] for c in again["cases"]], ["5.in"])
        self.assertEqual(again["problem"]["tests"], 5)

        # 原来那组测例没被动过
        self.assertEqual((tdir / "1.in").read_text(encoding="utf-8"), "1 2\n")

    def test_05_batch_import_boundaries(self):
        self.make_problem("batch-bad")
        tdir = self.tmp / "problems" / "batch-bad" / "tests"
        before = sorted(p.name for p in tdir.iterdir())

        cases = [
            ({}, "字符串"),
            ({"text": 123}, "字符串"),
            ({"text": ""}, "为空"),
            ({"text": "   \n\n\t"}, "为空"),
            ({"text": "1 2\n3\n"}, "分隔标记"),
            ({"text": "=== IN ===\n1 2\n"}, "缺少"),
            ({"text": "=== OUT ===\n3\n=== IN ===\n1 2\n"}, "顺序"),
            ({"text": "=== IN ===\n1\n=== OUT ===\n1\n=== OUT ===\n2\n"}, "顺序"),
            ({"text": "=== IN ===\n=== OUT ===\n"}, "同时为空"),
            ({"text": "垃圾文本\n=== IN ===\n1\n=== OUT ===\n1\n"}, "不是"),
        ]
        for body, hint in cases:
            resp = self.api("POST", "/api/problems/batch-bad/cases/batch", body, want=400)
            self.assertIn(hint, resp["error"], f"{body!r} 的报错里应包含「{hint}」")

        # 题目不存在 / 题号不合法
        self.api("POST", "/api/problems/no-such-problem/cases/batch",
                 {"text": "=== IN ===\n1\n=== OUT ===\n1\n"}, want=400)
        escaped = self.api("POST", "/api/problems/..%2Fescape/cases/batch",
                           {"text": "=== IN ===\n1\n=== OUT ===\n1\n"}, want=400)
        self.assertIn("不合法", escaped["error"])

        # 失败请求一个文件都不能落盘
        self.assertEqual(sorted(p.name for p in tdir.iterdir()), before)

    def test_06_batch_import_limits(self):
        self.make_problem("batch-limit")
        tdir = self.tmp / "problems" / "batch-limit" / "tests"
        before = sorted(p.name for p in tdir.iterdir())

        too_many = "".join(f"=== IN ===\n{i}\n=== OUT ===\n{i}\n" for i in range(101))
        resp = self.api("POST", "/api/problems/batch-limit/cases/batch",
                        {"text": too_many}, want=400)
        self.assertIn("最多", resp["error"])

        big_case = "=== IN ===\n" + "x" * (1024 * 1024 + 16) + "\n=== OUT ===\n1\n"
        resp = self.api("POST", "/api/problems/batch-limit/cases/batch",
                        {"text": big_case}, want=400)
        self.assertIn("太大", resp["error"])

        huge = "".join("=== IN ===\n" + "y" * (900 * 1024) + "\n=== OUT ===\n1\n"
                       for _ in range(5))
        resp = self.api("POST", "/api/problems/batch-limit/cases/batch",
                        {"text": huge}, want=400)
        self.assertIn("太大", resp["error"])

        self.assertEqual(sorted(p.name for p in tdir.iterdir()), before)

        # 刚好 100 组是允许的
        exact = "".join(f"=== IN ===\n{i}\n=== OUT ===\n{i}\n" for i in range(100))
        data = self.api("POST", "/api/problems/batch-limit/cases/batch", {"text": exact})
        self.assertEqual(data["created"], 100)
        self.assertEqual(data["problem"]["tests"], 101)


class CodeDiffTest(unittest.TestCase):
    _results = None

    @classmethod
    def setUpClass(cls):
        cls.app_js = APP_JS.read_text(encoding="utf-8")
        cls.index_html = INDEX_HTML.read_text(encoding="utf-8")
        cls.style_css = STYLE_CSS.read_text(encoding="utf-8")

    def run_harness(self):
        if CodeDiffTest._results is not None:
            return CodeDiffTest._results
        html = DIFF_HARNESS.replace("__APP_JS__", APP_JS.as_uri())
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "diff.html"
            page.write_text(html, encoding="utf-8")
            proc = subprocess.run(
                [BROWSER, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
                 "--user-data-dir=" + str(Path(tmp) / "profile"), "--dump-dom", page.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        m = re.search(r'<pre id="out">(.*?)</pre>', proc.stdout or "", re.S)
        self.assertIsNotNone(m, f"无头 Chrome 没有吐回结果：\n{proc.stdout[:2000]}\n{proc.stderr[:2000]}")
        CodeDiffTest._results = json.loads(urllib.parse.unquote(m.group(1)))
        return CodeDiffTest._results

    # ---------- ③ 行级 Diff 算法 ----------

    def test_01_diff_algorithm(self):
        if not BROWSER:
            self.skipTest("本机没有 Chrome / Chromium / Edge，跳过 JS 逻辑校验")
        got = self.run_harness()
        self.assertNotIn("error", got, f"页面脚本抛错：{got.get('error')}")

        self.assertEqual(got["identical"], "same,same,same")
        self.assertEqual(json.loads(got["addMiddle"]), [
            {"type": "same", "oldNo": 1, "newNo": 1, "text": "a"},
            {"type": "add", "oldNo": None, "newNo": 2, "text": "X"},
            {"type": "same", "oldNo": 2, "newNo": 3, "text": "b"},
        ])
        self.assertEqual(json.loads(got["delMiddle"]), [
            {"type": "same", "oldNo": 1, "newNo": 1, "text": "a"},
            {"type": "del", "oldNo": 2, "newNo": None, "text": "X"},
            {"type": "same", "oldNo": 3, "newNo": 2, "text": "b"},
        ])
        self.assertEqual(got["replace"], "same,del,add,same")
        self.assertEqual(json.loads(got["replaceStats"]),
                         {"added": 1, "removed": 1, "same": 2})

        # CRLF / 末尾换行 / 空输入
        self.assertEqual(got["crlf"], "same,same")
        self.assertEqual(got["trailingNewline"], "same")
        self.assertEqual(json.loads(got["emptyOld"]),
                         [{"type": "add", "oldNo": None, "newNo": 1, "text": "a"}])
        self.assertEqual(got["emptyBoth"], "")
        self.assertEqual(got["nullSafe"], "")

        # 超出 DP 上限时退化成整段替换，不卡死
        self.assertEqual(got["bigRows"], 4200)
        self.assertEqual(got["bigFirst"], "del")
        self.assertEqual(got["bigLast"], "add")

        # 「只看改动」把远距离的未改动行压成 gap
        self.assertIn("gap:38", got["focusGap"])
        self.assertEqual(got["focusCount"], 17)

    # ---------- ③ 纯 DOM 渲染 ----------

    def test_02_diff_dom_rendering(self):
        if not BROWSER:
            self.skipTest("本机没有 Chrome / Chromium / Edge，跳过 DOM 渲染校验")
        got = self.run_harness()
        self.assertNotIn("error", got, f"页面脚本抛错：{got.get('error')}")

        self.assertEqual(got["stat"], "+1 / -0")
        self.assertIn("提交 #1 → 当前编辑器", got["head"])
        self.assertEqual(got["headers"], ["旧", "新", "", "代码"])
        self.assertEqual(got["rows"], [
            "same| |int a;",
            "add|+|int c;",
            "same| |int b;",
        ])

        # 「只看改动」→「显示全部」能切回完整文件
        self.assertEqual(got["toggle"], [8, 31])
        self.assertEqual(got["toggleLabel"], "只看改动")
        self.assertEqual(got["fullLabel"], "只看改动")

        # 代码里的尖括号永远只是文本：零子元素、零 <img>
        self.assertEqual(got["xssChildren"], 0)
        self.assertEqual(got["xssImgs"], 0)
        self.assertEqual(got["xssText"], 'cout << "<img src=x onerror=alert(1)>";')

        # 完全一致时不渲染表格
        self.assertEqual(got["sameRows"], 0)
        self.assertIn("完全一致", got["sameText"])

    # ---------- 静态契约 ----------

    def test_03_diff_static_contract(self):
        js = self.app_js
        for marker in ("/* ==================== 代码行级 Diff（纯函数 + 纯 DOM 渲染） ==================== */",
                       "/* ==================== 代码行级 Diff 结束 ==================== */",
                       "function diffLines(oldText, newText)",
                       "function diffStats(rows)",
                       "function diffFocusRows(rows, context)",
                       "function buildCodeDiffView(opts)",
                       "const DIFF_DP_LIMIT", "const DIFF_MAX_ROWS", "const DIFF_CONTEXT"):
            self.assertIn(marker, js, f"app.js 缺少 {marker}")

        block = js[js.index("/* ==================== 代码行级 Diff（纯函数 + 纯 DOM 渲染）"):
                   js.index("/* ==================== 代码行级 Diff 结束")]
        # 纯 DOM：只用 createElement + textContent
        self.assertIn("document.createElement", block)
        self.assertIn("textContent =", block)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(bad, block, f"Diff 渲染不允许使用 {bad}")

        # 交互层：历史列表里的「对比」按钮 + 两个对比目标
        for marker in ("async function openCodeDiff(sid, mode)",
                       "function closeCodeDiff()",
                       "function previousSubmissionOf(sid)",
                       "function renderCodeDiff(box, payload)",
                       "openCodeDiff(x.id, 'editor')",
                       "openCodeDiff(diffState.sid, 'prev')",
                       "'对比当前编辑器'", "'对比上一发提交'"):
            self.assertIn(marker, js, f"app.js 缺少 {marker}")

        html = self.index_html
        self.assertIn('id="code-diff"', html)
        self.assertIn('class="code-diff-panel"', html)

        css = self.style_css
        for marker in (".code-diff-panel", ".code-diff-head", ".code-diff-table",
                       ".code-diff-table tr.add", ".code-diff-table tr.del",
                       ".code-diff-table tr.gap"):
            self.assertIn(marker, css, f"style.css 缺少 {marker}")

        self.assertEqual(unbalanced(js_skeleton(js)), "", "app.js 括号不配平")


class FrontendUpgradeContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_js = APP_JS.read_text(encoding="utf-8")
        cls.index_html = INDEX_HTML.read_text(encoding="utf-8")
        cls.style_css = STYLE_CSS.read_text(encoding="utf-8")

    # ---------- ① 编译选项开关 ----------

    def test_01_compile_switch_ui(self):
        html = self.index_html
        for scope in ("practice", "contest", "duipai"):
            self.assertIn(f'id="cpp-std-{scope}"', html)
            self.assertIn(f'id="btn-opt-{scope}"', html)
        self.assertGreaterEqual(html.count('class="mini cpp-std-select"'), 3)
        self.assertGreaterEqual(html.count("cpp-opt-toggle"), 3)
        self.assertIn('<option value="c++17">C++17</option>', html)
        self.assertIn('<option value="c++20">C++20</option>', html)

        js = self.app_js
        for marker in ("const CPP_STD_KEY = 'oj_cpp_std'", "const CPP_OPT_KEY = 'oj_cpp_opt'",
                       "const CPP_STD_CHOICES = ['c++17', 'c++20']",
                       "function readCompileOptions()", "function syncCompileControls()",
                       "function initCompileOptions()", "initCompileOptions();"):
            self.assertIn(marker, js, f"app.js 缺少 {marker}")
        # 三个会真正编译的请求都要带上编译选项
        self.assertEqual(js.count("readCompileOptions())"), 4,
                         "自测运行 / 练习提交 / 机试提交 / 对拍 都要带上编译选项")
        for path in ("'/api/run_custom'", "'/api/practice/submit'",
                     "/api/contests/${encodeURIComponent(state.contest.id)}/submit",
                     "'/api/duipai/run'"):
            self.assertIn(path, js)

        # 默认值 = 现有行为（c++17 + 开优化）
        self.assertIn("let std = 'c++17';", js)
        self.assertIn("let optimize = true;", js)

        css = self.style_css
        for marker in (".compile-switch", ".cpp-std-select", ".cpp-opt-toggle.on"):
            self.assertIn(marker, css, f"style.css 缺少 {marker}")

    # ---------- ② 批量导入面板 ----------

    def test_02_batch_import_panel(self):
        html = self.index_html
        for marker in ('id="case-batch"', 'id="case-batch-text"', 'id="btn-case-batch"',
                       "=== IN ===", "=== OUT ==="):
            self.assertIn(marker, html, f"index.html 缺少 {marker}")

        js = self.app_js
        for marker in ("async function batchImportCases()",
                       "$('#btn-case-batch').addEventListener('click', batchImportCases)",
                       "/cases/batch"):
            self.assertIn(marker, js, f"app.js 缺少 {marker}")

        css = self.style_css
        for marker in (".case-batch", ".case-batch summary", ".case-batch textarea"):
            self.assertIn(marker, css, f"style.css 缺少 {marker}")

    # ---------- 零 CDN / 零 innerHTML / 零硬编码绝对路径 ----------

    def test_03_no_cdn_no_innerhtml_no_abs_path(self):
        code = strip_js_comments(self.app_js)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(bad, code, f"app.js 不允许使用 {bad}")
        low = code.replace("http://www.w3.org/2000/svg", "").lower()
        for bad in ("http://", "https://", "unpkg.com", "jsdelivr", "cdnjs", "googleapis"):
            self.assertNotIn(bad, low, f"app.js 不允许引用外部资源：{bad}")

        self.assertNotIn("http://", self.index_html)
        self.assertNotIn("https://", self.index_html)
        for bad in ("https://", "unpkg.com", "jsdelivr", "cdnjs", "googleapis"):
            self.assertNotIn(bad, self.style_css.lower())

        for name, src in (("app.js", self.app_js), ("index.html", self.index_html),
                          ("style.css", self.style_css)):
            for bad in ("D:\\", "D:/", "C:\\Users", "C:/Users"):
                self.assertNotIn(bad, src, f"{name} 不允许硬编码绝对路径：{bad}")

        self.assertEqual(unbalanced(js_skeleton(self.app_js)), "", "app.js 括号不配平")

    # ---------- 深浅模式契约 ----------

    def test_04_dark_and_light_theme_contract(self):
        css = self.style_css
        self.assertIn('html[data-theme="dark"]', css)
        self.assertIn('html[data-theme="light"]', css)

        dark = css[css.index('html[data-theme="dark"]'):css.index('html[data-theme="light"]')]
        light = css[css.index('html[data-theme="light"]'):]
        for var in ("--panel", "--panel-2", "--line", "--text", "--muted", "--accent",
                    "--code-bg", "--gutter-text", "--diff-add", "--diff-del"):
            self.assertIn(var, dark, f"深色主题缺少 {var}")
            self.assertIn(var, light, f"浅色主题缺少 {var}")

        # 新增样式只吃主题变量，不写死颜色
        block = css[css.index("/* ==================== 编译选项 / 批量导入测例 / 提交代码 Diff"):]
        for var in ("var(--panel)", "var(--panel-2)", "var(--line)", "var(--text)",
                    "var(--muted)", "var(--accent)", "var(--diff-add)", "var(--diff-del)"):
            self.assertIn(var, block, f"新增样式缺少主题变量 {var}")
        self.assertNotRegex(block, r"#[0-9a-fA-F]{3,8}\b", "新增样式不允许写死颜色")

    # ---------- 文档 ----------

    def test_05_audit_doc_and_readme(self):
        self.assertTrue(AUDIT_DOC.is_file(), "缺少 docs/COMPETITIVE_AUDIT.md")
        doc = AUDIT_DOC.read_text(encoding="utf-8")
        for marker in ("CPH", "Competitive Companion", "Luogu", "洛谷",
                       "Codeforces Custom Invocation", "LeetCode Playground",
                       "我们已经领先", "我们还落后", "真实刷题痛点"):
            self.assertIn(marker, doc, f"竞品对标文档缺少「{marker}」")
        for marker in ("c++17", "c++20", "-O2", "批量导入", "Diff"):
            self.assertIn(marker, doc, f"竞品对标文档缺少「{marker}」")

        readme = README.read_text(encoding="utf-8")
        head = readme[:readme.index("## 环境")]
        self.assertIn("给同学的 2 步本地启动", head)
        self.assertEqual(len(re.findall(r"^\d\. ", head, re.M)), 2)
        for marker in ("## 环境", "## 1. 建题目", "## 2. 评测", "## 3. 对拍", "## 4. 网页工作台"):
            self.assertIn(marker, readme, f"README 缺少 {marker}")
        for marker in ("与同类工具的差异", "快捷键速查", "批量导入", "代码 Diff",
                       "c++20", "-O2"):
            self.assertIn(marker, readme, f"README 缺少「{marker}」")


if __name__ == "__main__":
    unittest.main(verbosity=2)
