# -*- coding: utf-8 -*-
r"""server.py 的 HTTP API 测试（只碰临时目录，不污染仓库）。

约定与 test_judge_edge.py 一致：
  * 把 problems/ 复制到临时目录，ojlib.PROBLEMS_DIR / BUILD_DIR、
    server.CONTESTS_DIR / PRACTICE_DIR 全部指过去；config.json 只读加载。
  * HTTP 服务监听 127.0.0.1:0（随机空闲端口），测试结束 shutdown + server_close。
  * 被测代码只用于仓库自带的 demo-apb 演示题，以及 selftest/ 里 demo-sum 的自造对拍示例，
    不对应任何真实 OJ 题目。

运行：
    C:\msys64\ucrt64\bin\python.exe -W error::ResourceWarning -m unittest discover -s tests -v
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ojlib  # noqa: E402
import server  # noqa: E402

AC_CODE = (
    "#include <cstdio>\n"
    "int main() {\n"
    "    long long a, b;\n"
    "    scanf(\"%lld %lld\", &a, &b);\n"
    "    printf(\"%lld\\n\", a + b);\n"
    "    return 0;\n"
    "}\n"
)
WA_CODE = AC_CODE.replace("a + b", "a - b")
WARN_CODE = (
    "#include <cstdio>\n"
    "int main() {\n"
    "    int unused_value = 42;\n"
    "    printf(\"ok\\n\");\n"
    "    return 0;\n"
    "}\n"
)
CE_CODE = "int main() { this is not c++ }\n"
RE_CODE = (
    "#include <cstdio>\n"
    "#include <cstdlib>\n"
    "int main() {\n"
    "    fprintf(stderr, \"boom\\n\");\n"
    "    abort();\n"
    "}\n"
)


def plain(text):
    """Windows 下被测程序输出的是 CRLF，比对前统一成 LF。"""
    return (text or "").replace("\r\n", "\n")


class ServerApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="oj-server-api-"))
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

    # ---------- 工具 ----------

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

    # ---------- 静态资源与题目 ----------

    def test_01_static_and_problem_meta(self):
        stat, _html = self._raw_get("/")
        self.assertEqual(stat, 200)
        self.assertIn("<title>", _html)
        self.assertIn("/app.js", _html)
        html = self.api("GET", "/api/problems")
        ids = [p["id"] for p in html["problems"]]
        self.assertIn("demo-apb", ids)
        demo = next(p for p in html["problems"] if p["id"] == "demo-apb")
        self.assertEqual(demo["tests"], 5)
        self.assertIn("A+B", demo["title"])
        self.assertIn("边界条件", html["manual_reasons"])

        meta = self.api("GET", "/api/problems/demo-apb/statement")
        self.assertIn("A+B", meta["title"])
        self.assertIn("a + b", meta["statement"])

        samples = self.api("GET", "/api/problems/demo-apb/samples")
        self.assertEqual(samples["id"], "demo-apb")
        self.assertEqual(len(samples["samples"]), 2)
        self.assertEqual(samples["samples"][0]["input"].strip(), "1 2")
        self.assertEqual(samples["samples"][0]["output"].strip(), "3")

        missing = self.api("GET", "/api/problems/no-such-problem/statement", want=400)
        self.assertIn("不存在", missing["error"])
        self.api("GET", "/api/problems/no-such-problem/samples", want=400)

    def _raw_get(self, path):
        url = f"http://127.0.0.1:{self.port}{path}"
        with urllib.request.urlopen(url, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")

    # ---------- 自测运行 ----------

    def test_02_run_custom_ok(self):
        payload = self.api("POST", "/api/run_custom", {
            "code": AC_CODE, "stdin": "1 2\n", "time_limit": 5})
        self.assertTrue(payload["compile"]["ok"])
        run = payload["run"]
        self.assertIsNotNone(run)
        self.assertEqual(run["status"], "OK")
        self.assertEqual(run["returncode"], 0)
        self.assertEqual(plain(run["stdout"]), "3\n")
        self.assertGreater(run["peak_memory_kb"] or 0, 0)
        self.assertGreaterEqual(run["seconds"], 0)

    def test_03_run_custom_warning(self):
        payload = self.api("POST", "/api/run_custom", {"code": WARN_CODE})
        self.assertTrue(payload["compile"]["ok"])
        self.assertIn("unused", payload["compile"]["warnings"])
        self.assertEqual(plain(payload["run"]["stdout"]), "ok\n")

    def test_04_run_custom_ce(self):
        payload = self.api("POST", "/api/run_custom", {"code": CE_CODE})
        comp = payload["compile"]
        self.assertFalse(comp["ok"])
        self.assertIsNone(payload["run"])
        self.assertIn("error", comp["output"])

    def test_05_run_custom_re(self):
        payload = self.api("POST", "/api/run_custom", {"code": RE_CODE})
        self.assertTrue(payload["compile"]["ok"])
        run = payload["run"]
        self.assertEqual(run["status"], "OK")
        self.assertNotEqual(run["returncode"], 0)
        self.assertIn("boom", run["stderr"])

    def test_06_run_custom_validation(self):
        self.api("POST", "/api/run_custom", {"code": "  "}, want=400)
        self.api("POST", "/api/run_custom", {"code": AC_CODE, "time_limit": 0}, want=400)
        self.api("POST", "/api/run_custom", {"code": AC_CODE, "stdin": 123}, want=400)

    # ---------- 单题练习 ----------

    def test_07_practice_submit_ac_and_wa(self):
        ac = self.api("POST", "/api/practice/submit", {
            "problem_id": "demo-apb", "code": AC_CODE})["submission"]
        self.assertEqual(ac["verdict"], "AC")
        self.assertEqual(ac["passed"], ac["total"])
        self.assertEqual(ac["total"], 5)
        self.assertGreater(ac["peak_memory_kb"] or 0, 0)
        self.assertIn("compile_seconds", ac)
        self.assertEqual(len(ac["tests"]), 5)
        for test in ac["tests"]:
            self.assertEqual(test["verdict"], "AC")
            self.assertIn("peak_memory_kb", test)

        wa = self.api("POST", "/api/practice/submit", {
            "problem_id": "demo-apb", "code": WA_CODE})["submission"]
        self.assertEqual(wa["verdict"], "WA")
        self.assertLess(wa["passed"], wa["total"])
        self.assertTrue(wa["reason"])
        failing = [t for t in wa["tests"] if t["verdict"] != "AC"]
        self.assertTrue(failing)
        diff = failing[0].get("diff")
        self.assertIsNotNone(diff)
        self.assertEqual(diff["line"], 1)
        self.assertTrue(diff["expected_context"])
        self.assertTrue(diff["actual_context"])
        self.assertEqual(failing[0]["expected_preview"].strip(), "3")
        self.assertEqual(failing[0]["actual_preview"].strip(), "-1")

        history = self.api("GET", "/api/practice/history")["history"]
        ids = [item["id"] for item in history]
        self.assertIn(ac["id"], ids)
        self.assertIn(wa["id"], ids)
        latest = next(item for item in history if item["id"] == wa["id"])
        self.assertEqual(latest["problem_id"], "demo-apb")
        self.assertEqual(latest["verdict"], "WA")
        self.assertIsNotNone(latest["max_ms"])

        detail = self.api("GET", f"/api/practice/submissions/{ac['id']}")
        self.assertEqual(detail["submission"]["verdict"], "AC")
        self.assertIn("a + b", detail["code"])

        missing = self.api("GET", "/api/practice/submissions/999999", want=400)
        self.assertIn("不存在", missing["error"])

    # ---------- 新建题目 ----------

    def test_08_create_problem(self):
        created = self.api("POST", "/api/problems", {
            "id": "api-echo",
            "statement": "# API 回显\n\n回显一行输入。\n",
            "samples": [{"input": "hello", "output": "hello\n"}],
            "time_limit": 2,
        })["problem"]
        self.assertEqual(created["id"], "api-echo")
        self.assertEqual(created["tests"], 1)
        self.assertAlmostEqual(created["time_limit"], 2.0)

        samples = self.api("GET", "/api/problems/api-echo/samples")
        self.assertEqual(len(samples["samples"]), 1)
        self.assertEqual(samples["samples"][0]["input"], "hello\n")
        self.assertEqual(samples["samples"][0]["output"], "hello\n")

        dup = self.api("POST", "/api/problems", {"id": "api-echo"}, want=400)
        self.assertIn("已存在", dup["error"])
        bad = self.api("POST", "/api/problems", {"id": "../escape"}, want=400)
        self.assertIn("不合法", bad["error"])
        empty = self.api("POST", "/api/problems", {
            "id": "api-empty", "samples": [{"input": "1\n", "output": "  "}]}, want=400)
        self.assertIn("期望输出", empty["error"])

    # ---------- 比赛全流程 ----------

    def test_09_contest_flow(self):
        created = self.api("POST", "/api/contests", {
            "problem_ids": ["demo-apb"], "duration_minutes": 5})["contest"]
        cid = created["id"]
        self.assertEqual(created["status"], "running")
        self.assertGreater(created["remaining_seconds"], 0)
        self.assertEqual(created["problems"][0]["id"], "demo-apb")

        submitted = self.api("POST", f"/api/contests/{cid}/submit", {
            "problem_id": "demo-apb", "code": AC_CODE})
        sub = submitted["submission"]
        self.assertEqual(sub["verdict"], "AC")
        self.assertEqual(sub["manual_reason"], None)
        self.assertGreater(sub["peak_memory_kb"] or 0, 0)
        self.assertIn("tests", sub)
        self.assertEqual(len(sub["tests"]), 5)
        self.assertEqual(submitted["contest"]["summary"]["demo-apb"]["ac"], True)

        tagged = self.api("POST", f"/api/contests/{cid}/tag", {
            "submission_id": sub["id"], "reason": "边界条件"})
        tagged_sub = tagged["contest"]["submissions"][0]
        self.assertEqual(tagged_sub["manual_reason"], "边界条件")

        code = self.api("GET", f"/api/contests/{cid}/submissions/{sub['id']}")
        self.assertIn("a + b", code["code"])

        finished = self.api("POST", f"/api/contests/{cid}/finish", {})
        self.assertEqual(finished["contest"]["status"], "finished")
        self.assertIn("机试复盘", finished["review"])
        self.assertIn("demo-apb", finished["review"])

        review = self.api("GET", f"/api/contests/{cid}/review")
        self.assertTrue(review["path"].endswith("review.md"))
        self.assertIn("机试复盘", review["markdown"])
        self.assertTrue((self.tmp / "contests" / cid / "review.md").is_file())

        again = self.api("POST", f"/api/contests/{cid}/submit", {
            "problem_id": "demo-apb", "code": AC_CODE}, want=400)
        self.assertIn("已结束", again["error"])

        listing = self.api("GET", "/api/contests")["contests"]
        row = next(c for c in listing if c["id"] == cid)
        self.assertEqual(row["status"], "finished")
        self.assertEqual(row["ac_count"], 1)
        self.assertEqual(row["submissions"], 1)

    # ---------- 可视化对拍 ----------

    def _demo_sources(self):
        demo = self.api("GET", "/api/duipai/demo")
        self.assertEqual(demo["problem_id"], "demo-sum")
        for key in ("my_code", "brute_code", "gen_code"):
            self.assertTrue(demo[key].strip())
        return demo

    def _duipai_body(self, demo, **over):
        body = {
            "my_code": demo["my_code"],
            "brute_code": demo["brute_code"],
            "gen_code": demo["gen_code"],
            "count": 12,
            "time_limit": 2.0,
            "seed": 20260101,
        }
        body.update(over)
        return body

    def test_10_duipai_all_match(self):
        demo = self._demo_sources()
        res = self.api("POST", "/api/duipai/run",
                       self._duipai_body(demo, my_code=demo["brute_code"], count=6))
        self.assertEqual(res["stage"], "done")
        self.assertFalse(res["found"])
        self.assertIsNone(res["counterexample"])
        self.assertIsNone(res["stopped"])
        self.assertEqual(res["count"], 6)
        self.assertEqual(res["ran"], 6)
        self.assertEqual(res["passed"], 6)
        self.assertEqual(res["skipped"], 0)
        self.assertEqual(len(res["rounds"]), 6)
        self.assertTrue(all(r["verdict"] == "AC" for r in res["rounds"]))
        self.assertTrue(res["compile"]["my"]["ok"])
        self.assertTrue(res["compile"]["brute"]["ok"])
        self.assertGreaterEqual(res["seconds"], 0)

    def test_11_duipai_finds_wa_counterexample(self):
        demo = self._demo_sources()
        res = self.api("POST", "/api/duipai/run", self._duipai_body(demo, count=40))
        self.assertTrue(res["found"])
        ce = res["counterexample"]
        self.assertEqual(ce["verdict"], "WA")
        self.assertEqual(ce["reason"], "输出不一致")
        self.assertLessEqual(ce["iteration"], 40)
        self.assertEqual(res["ran"], ce["iteration"])
        self.assertEqual(res["passed"], ce["iteration"] - 1)
        self.assertEqual(res["rounds"][-1]["verdict"], "WA")

        # demo-sum 的示例 bug：n 是 7 的倍数时多 1
        n = int(ce["input"].strip())
        self.assertEqual(n % 7, 0)
        expected = n * (n + 1) // 2
        self.assertEqual(plain(ce["brute_output"]).strip(), str(expected))
        self.assertEqual(plain(ce["my_output"]).strip(), str(expected + 1))
        self.assertEqual(ce["diff"]["line"], 1)
        self.assertEqual(ce["diff"]["brute_line"], str(expected))
        self.assertEqual(ce["diff"]["my_line"], str(expected + 1))

        ctx = ce["diff_context"]
        self.assertEqual(ctx["line"], 1)
        self.assertTrue(ctx["brute_context"])
        self.assertTrue(ctx["my_context"])
        self.assertEqual(ctx["brute_context"][0]["text"], str(expected))
        self.assertEqual(ctx["my_context"][0]["text"], str(expected + 1))

        self.assertEqual(ce["case"]["input"], ce["input"])
        self.assertEqual(plain(ce["case"]["output"]).strip(), str(expected))

    def test_12_duipai_reports_runtime_error(self):
        demo = self._demo_sources()
        res = self.api("POST", "/api/duipai/run",
                       self._duipai_body(demo, my_code=RE_CODE, count=3))
        self.assertTrue(res["found"])
        ce = res["counterexample"]
        self.assertEqual(ce["verdict"], "RE")
        self.assertIn("运行错误", ce["reason"])
        self.assertEqual(ce["iteration"], 1)
        self.assertEqual(res["ran"], 1)
        self.assertNotEqual(ce["my_returncode"], 0)
        self.assertIn("boom", ce["my_stderr"])
        self.assertIsNone(ce["diff"])
        self.assertIsNone(ce["diff_context"])
        self.assertIsNotNone(ce["case"])
        self.assertTrue(ce["case"]["input"].strip())

    def test_13_duipai_validation_and_compile_error(self):
        demo = self._demo_sources()
        base = self._duipai_body(demo)
        for key in ("my_code", "brute_code", "gen_code"):
            self.api("POST", "/api/duipai/run", dict(base, **{key: "  "}), want=400)
        for bad in ({"count": 0}, {"count": 201}, {"count": "abc"},
                    {"time_limit": 0}, {"time_limit": "x"}, {"seed": "x"}):
            self.api("POST", "/api/duipai/run", dict(base, **bad), want=400)

        res = self.api("POST", "/api/duipai/run", dict(base, my_code=CE_CODE, count=2))
        self.assertEqual(res["stage"], "compile")
        self.assertFalse(res["compile"]["my"]["ok"])
        self.assertIn("error", res["compile"]["my"]["output"])
        self.assertIn("编译失败", res["error"])
        self.assertFalse(res["found"])
        self.assertIsNone(res["counterexample"])
        self.assertEqual(res["ran"], 0)

    # ---------- 反例沉淀为测例 ----------

    def test_14_add_case_closes_the_loop(self):
        created = self.api("POST", "/api/problems", {
            "id": "api-addcase",
            "statement": "# 追加测例\n",
            "samples": [{"input": "1 2\n", "output": "3\n"}],
        })["problem"]
        self.assertEqual(created["tests"], 1)

        added = self.api("POST", "/api/problems/api-addcase/add_case",
                         {"input": "5 7\n", "output": "12\n"})
        self.assertEqual(added["case"]["name"], "2.in")
        self.assertEqual(added["problem"]["tests"], 2)
        tdir = self.tmp / "problems" / "api-addcase" / "tests"
        self.assertEqual((tdir / "2.in").read_text(encoding="utf-8"), "5 7\n")
        self.assertEqual((tdir / "2.out").read_text(encoding="utf-8"), "12\n")

        # 沉淀出来的测例能直接被评测机读到
        sub = self.api("POST", "/api/practice/submit", {
            "problem_id": "api-addcase", "code": AC_CODE})["submission"]
        self.assertEqual(sub["verdict"], "AC")
        self.assertEqual(sub["total"], 2)

        missing = self.api("POST", "/api/problems/no-such-problem/add_case",
                           {"input": "1\n", "output": "1\n"}, want=400)
        self.assertIn("不存在", missing["error"])
        self.api("POST", "/api/problems/api-addcase/add_case",
                 {"input": 1, "output": "1"}, want=400)
        self.api("POST", "/api/problems/api-addcase/add_case",
                 {"input": "  ", "output": ""}, want=400)
        escaped = self.api("POST", "/api/problems/..%2Fescape/add_case",
                           {"input": "1\n", "output": "1\n"}, want=400)
        self.assertIn("不合法", escaped["error"])

        # 仓库题目没有被污染
        problems = self.api("GET", "/api/problems")["problems"]
        demo = next(p for p in problems if p["id"] == "demo-apb")
        self.assertEqual(demo["tests"], 5)

    # ---------- 前端静态契约 ----------

    def test_15_frontend_contract(self):
        _status, html = self._raw_get("/")
        for marker in ("btn-mode-duipai", "可视化对拍", 'id="view-duipai"',
                       'id="code-dp-my"', 'id="code-dp-brute"', 'id="code-dp-gen"',
                       'id="btn-dp-run"', 'id="btn-dp-demo"', 'id="dp-problem"',
                       'id="review-dashboard"'):
            self.assertIn(marker, html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

        _status, js = self._raw_get("/app.js")
        for marker in ("/api/duipai/run", "/api/duipai/demo", "/add_case",
                       "http://www.w3.org/2000/svg", "buildTimelineSvg",
                       "buildDistributionSvg", "renderReviewDashboard",
                       "一键把这组反例加入当前题目的测试集"):
            self.assertIn(marker, js)

        _status, css = self._raw_get("/style.css")
        for marker in (".dp-grid", ".dp-io", ".rv-svg", ".rv-dot", ".rv-stuck"):
            self.assertIn(marker, css)

    # ---------- 编辑器增强契约（括号配对 / 语法高亮层 / 智能补全 / 快捷键） ----------

    def test_16_editor_enhancement_contract(self):
        _status, html = self._raw_get("/")
        # 五个编辑器都有同步高亮层
        for key in ("practice", "contest", "dp-my", "dp-brute", "dp-gen"):
            self.assertIn(f'id="hl-{key}"', html)
            self.assertIn(f'id="code-{key}"', html)
        self.assertIn('class="code-hl"', html)
        self.assertIn('id="ac-popup"', html)
        # 工具栏：插入模板 + 自动配对开关
        for marker in ("btn-tpl-practice", "btn-tpl-contest", "btn-tpl-dp-my",
                       "btn-tpl-dp-brute", "btn-tpl-dp-gen", "btn-autopair-practice",
                       "btn-autopair-contest", "btn-autopair-dp", "autopair-toggle"):
            self.assertIn(marker, html)
        # 纯静态：HTML 里不能出现任何外链
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("//cdn", html)

        _status, js = self._raw_get("/app.js")
        for marker in (
            # 语法高亮层
            "tokenizeCpp", "paintHighlight", "findBracketPair", "renderHighlight",
            "CPP_KEYWORDS", "CPP_TYPES", "CPP_FUNCS", "CPP_HEADERS",
            # 括号 / 引号自动配对
            "handleAutoPair", "PAIR_OPEN", "PAIR_CLOSE", "autoPairEnabled", "setAutoPair",
            # 智能补全
            "class AutoComplete", "completionsFor", "AC_ITEMS", "SNIPPETS", "ac-popup",
            # 快捷键与模板
            "toggleComment", "moveLines", "duplicateLineDown", "insertTemplate", "TEMPLATES",
            # 撤销栈
            "execCommand('insertText'",
        ):
            self.assertIn(marker, js)
        self.assertIn("oj_autopair", js)
        # 高亮层必须用 textContent / DOM 节点构造，绝不拼 innerHTML
        paint = re.search(r"function paintHighlight\(.*?\n}\n", js, re.S)
        self.assertIsNotNone(paint, "找不到 paintHighlight")
        self.assertIn("textContent", paint.group(0))
        self.assertNotIn("innerHTML", paint.group(0))
        # 零外部 CDN
        for bad in ("https://", "unpkg.com", "jsdelivr", "cdnjs", "googleapis", "monaco", "codemirror"):
            self.assertNotIn(bad, js.lower())

        _status, css = self._raw_get("/style.css")
        for marker in (".code-hl", ".tok-kw", ".tok-type", ".tok-fn", ".tok-str", ".tok-num",
                       ".tok-com", ".tok-pp", ".tok-bm", ".ac-popup", ".ac-item", ".ac-measure",
                       "caret-color"):
            self.assertIn(marker, css)
        for bad in ("https://", "unpkg.com", "jsdelivr", "cdnjs", "googleapis"):
            self.assertNotIn(bad, css.lower())


    # ---------- 二次编辑题面 ----------

    def test_17_edit_statement(self):
        self.api("POST", "/api/problems", {
            "id": "api-edit",
            "statement": "# 旧标题\n\n旧的题面。\n",
            "samples": [{"input": "1 2\n", "output": "3\n"}],
        })

        updated = self.api("PUT", "/api/problems/api-edit/statement", {
            "statement": "# 新标题\n\n新的题面：a + b。\n"})
        self.assertEqual(updated["id"], "api-edit")
        self.assertIn("新标题", updated["title"])
        self.assertIn("a + b", updated["statement"])

        path = self.tmp / "problems" / "api-edit" / "statement.md"
        raw = path.read_bytes()
        self.assertEqual(raw.decode("utf-8"), "# 新标题\n\n新的题面：a + b。\n")
        self.assertNotIn(b"\r\n", raw)

        again = self.api("GET", "/api/problems/api-edit/statement")
        self.assertEqual(again["statement"], updated["statement"])
        row = next(p for p in self.api("GET", "/api/problems")["problems"]
                   if p["id"] == "api-edit")
        self.assertIn("新标题", row["title"])

        self.api("PUT", "/api/problems/api-edit/statement", {"statement": "   "}, want=400)
        self.api("PUT", "/api/problems/api-edit/statement", {"statement": 123}, want=400)
        self.api("PUT", "/api/problems/api-edit/statement", {}, want=400)
        missing = self.api("PUT", "/api/problems/no-such-problem/statement",
                           {"statement": "x"}, want=400)
        self.assertIn("不存在", missing["error"])
        escaped = self.api("PUT", "/api/problems/..%2Fescape/statement",
                           {"statement": "x"}, want=400)
        self.assertIn("不合法", escaped["error"])

    # ---------- 管理测例（列出 / 新增 / 删除） ----------

    def test_18_manage_cases(self):
        self.api("POST", "/api/problems", {
            "id": "api-cases",
            "statement": "# 测例管理\n",
            "samples": [{"input": "1 2\n", "output": "3\n"}],
        })

        listing = self.api("GET", "/api/problems/api-cases/cases")
        self.assertEqual(listing["id"], "api-cases")
        self.assertEqual(listing["count"], 1)
        self.assertEqual([c["name"] for c in listing["cases"]], ["1"])
        self.assertEqual(listing["cases"][0]["input_preview"], "1 2\n")
        self.assertEqual(listing["cases"][0]["output_preview"], "3\n")

        added = self.api("POST", "/api/problems/api-cases/add_case",
                         {"input": "5 7\n", "output": "12\n"})
        self.assertEqual(added["case"]["name"], "2.in")
        self.assertEqual(added["problem"]["tests"], 2)

        listing = self.api("GET", "/api/problems/api-cases/cases")
        self.assertEqual([c["name"] for c in listing["cases"]], ["1", "2"])
        self.assertEqual(listing["cases"][1]["input_preview"], "5 7\n")
        self.assertEqual(listing["cases"][1]["output_preview"], "12\n")

        deleted = self.api("DELETE", "/api/problems/api-cases/cases/1")
        self.assertEqual(deleted["id"], "api-cases")
        self.assertEqual(deleted["remaining"], 1)
        tdir = self.tmp / "problems" / "api-cases" / "tests"
        self.assertFalse((tdir / "1.in").exists())
        self.assertFalse((tdir / "1.out").exists())
        self.assertTrue((tdir / "2.in").is_file())
        self.assertTrue((tdir / "2.out").is_file())

        self.assertEqual([c["name"] for c in
                          self.api("GET", "/api/problems/api-cases/cases")["cases"]], ["2"])
        row = next(p for p in self.api("GET", "/api/problems")["problems"]
                   if p["id"] == "api-cases")
        self.assertEqual(row["tests"], 1)

        gone = self.api("DELETE", "/api/problems/api-cases/cases/1", want=400)
        self.assertIn("不存在", gone["error"])
        self.api("DELETE", "/api/problems/no-such-problem/cases/1", want=400)

        # 测例名必须是安全文件名：目录穿越、斜杠、点号、中文一律拦下，题目目录不能被破坏
        for bad in ("..%2F..%2Fstatement", "..", "a%2Fb", "x.y", "%E6%B5%8B%E4%BE%8B"):
            blocked = self.api("DELETE", f"/api/problems/api-cases/cases/{bad}", want=400)
            self.assertIn("不合法", blocked["error"])
        self.assertTrue((self.tmp / "problems" / "api-cases" / "statement.md").is_file())
        self.assertTrue((tdir / "2.in").is_file())

        # 没有配对 .out 的 .in 不进列表
        (tdir / "9.in").write_text("only input\n", encoding="utf-8")
        listing = self.api("GET", "/api/problems/api-cases/cases")
        self.assertEqual([c["name"] for c in listing["cases"]], ["2"])
        (tdir / "9.in").unlink()

        # 仓库题目没有被污染
        demo = next(p for p in self.api("GET", "/api/problems")["problems"]
                    if p["id"] == "demo-apb")
        self.assertEqual(demo["tests"], 5)

    # ---------- 删除题目（内置演示题受保护） ----------

    def test_19_delete_problem(self):
        self.api("POST", "/api/problems", {
            "id": "api-doomed",
            "statement": "# 待删除\n",
            "samples": [{"input": "1 2\n", "output": "3\n"}],
        })
        pdir = self.tmp / "problems" / "api-doomed"
        self.assertTrue(pdir.is_dir())

        gone = self.api("DELETE", "/api/problems/api-doomed")
        self.assertEqual(gone["id"], "api-doomed")
        self.assertTrue(gone["deleted"])
        self.assertFalse(pdir.exists())
        ids = [p["id"] for p in self.api("GET", "/api/problems")["problems"]]
        self.assertNotIn("api-doomed", ids)

        again = self.api("DELETE", "/api/problems/api-doomed", want=400)
        self.assertIn("不存在", again["error"])

        # 内置演示题是自测基线，任何时候都不许删
        for demo in ("demo-apb", "demo-sum"):
            blocked = self.api("DELETE", f"/api/problems/{demo}", want=400)
            self.assertIn("不能删除", blocked["error"])
            self.assertTrue((self.tmp / "problems" / demo / "tests" / "1.in").is_file())

        # 题号不合法 / 路径穿越一律拦下，problems/ 之外的东西不能被碰
        for bad in ("..%2Fescape", "%2E%2E", "a%2Fb", "%E6%B5%8B%E8%AF%95"):
            blocked = self.api("DELETE", f"/api/problems/{bad}", want=400)
            self.assertIn("不合法", blocked["error"])
        self.assertTrue((self.tmp / "problems" / "demo-apb" / "statement.md").is_file())
        self.assertTrue((ROOT / "problems" / "demo-apb" / "tests" / "1.in").is_file())
        self.assertTrue((ROOT / "problems" / "demo-sum" / "tests" / "1.in").is_file())

    # ---------- 直接编辑已有测例 ----------

    def test_20_edit_existing_case(self):
        self.api("POST", "/api/problems", {
            "id": "api-editcase",
            "statement": "# 改测例\n",
            "samples": [{"input": "1 2\n", "output": "3\n"}],
        })
        tdir = self.tmp / "problems" / "api-editcase" / "tests"

        full = self.api("GET", "/api/problems/api-editcase/cases/1")
        self.assertEqual(full["id"], "api-editcase")
        self.assertEqual(full["name"], "1")
        self.assertEqual(full["input"], "1 2\n")
        self.assertEqual(full["output"], "3\n")

        updated = self.api("PUT", "/api/problems/api-editcase/cases/1",
                           {"input": "10 20\r\n", "output": "30"})
        self.assertEqual(updated["input"], "10 20\n")
        self.assertEqual(updated["output"], "30\n")
        raw_in = (tdir / "1.in").read_bytes()
        self.assertEqual(raw_in.decode("utf-8"), "10 20\n")
        self.assertNotIn(b"\r", raw_in)
        self.assertEqual((tdir / "1.out").read_text(encoding="utf-8"), "30\n")

        listing = self.api("GET", "/api/problems/api-editcase/cases")
        self.assertEqual(listing["cases"][0]["input_preview"], "10 20\n")
        self.assertEqual(listing["cases"][0]["output_preview"], "30\n")

        # 只给一个字段时，另一个文件保持原样
        self.api("PUT", "/api/problems/api-editcase/cases/1", {"output": "31\n"})
        self.assertEqual((tdir / "1.in").read_text(encoding="utf-8"), "10 20\n")
        self.assertEqual((tdir / "1.out").read_text(encoding="utf-8"), "31\n")

        # 改完的测例直接被评测机读到（a+b=30，但期望输出是 31）
        sub = self.api("POST", "/api/practice/submit", {
            "problem_id": "api-editcase", "code": AC_CODE})["submission"]
        self.assertEqual(sub["verdict"], "WA")
        self.assertEqual(sub["total"], 1)

        missing = self.api("PUT", "/api/problems/api-editcase/cases/9",
                           {"input": "1\n", "output": "1\n"}, want=400)
        self.assertIn("不存在", missing["error"])
        self.api("GET", "/api/problems/api-editcase/cases/9", want=400)
        self.api("PUT", "/api/problems/no-such-problem/cases/1", {"input": "1\n"}, want=400)
        self.api("PUT", "/api/problems/api-editcase/cases/1", {}, want=400)
        self.api("PUT", "/api/problems/api-editcase/cases/1", {"input": 1}, want=400)
        self.api("PUT", "/api/problems/api-editcase/cases/1",
                 {"input": " ", "output": " "}, want=400)

        # 测例名必须是安全文件名：目录穿越、斜杠、点号、中文一律拦下
        for bad in ("..%2F..%2Fstatement", "..", "a%2Fb", "x.y", "%E6%B5%8B%E4%BE%8B"):
            blocked = self.api("PUT", f"/api/problems/api-editcase/cases/{bad}",
                               {"input": "1\n", "output": "1\n"}, want=400)
            self.assertIn("不合法", blocked["error"])
        self.assertTrue((self.tmp / "problems" / "api-editcase" / "statement.md").is_file())
        self.assertEqual((tdir / "1.in").read_text(encoding="utf-8"), "10 20\n")

    # ---------- 内联 SVG Favicon 与深色模式契约 ----------

    def test_21_favicon_and_dark_theme(self):
        _status, html = self._raw_get("/")
        self.assertIn('rel="icon"', html)
        self.assertIn("data:image/svg+xml;base64,", html)
        self.assertNotIn('href="data:,"', html)

        match = re.search(
            r'rel="icon"[^>]*href="data:image/svg\+xml;base64,([A-Za-z0-9+/=]+)"', html)
        self.assertIsNotNone(match, "找不到内联 SVG favicon")
        svg = base64.b64decode(match.group(1)).decode("utf-8")
        self.assertIn("http://www.w3.org/2000/svg", svg)
        self.assertIn("<rect", svg)
        self.assertIn("<circle", svg)
        self.assertEqual(svg.count("<path"), 3)          # < / > 三笔
        self.assertIn("#2563EB", svg)                    # 钴蓝圆角底
        self.assertIn("#52C41A", svg)                    # 右上角翠绿 AC 圆点
        self.assertIn("#FFFFFF", svg)                    # 亮白 </>
        self.assertIn("#000000", svg)                    # 黑色描边
        self.assertIn('stroke-width="2"', svg)

        _status, css = self._raw_get("/style.css")
        for marker in ("color-scheme: dark", "color-scheme: light", "select option",
                       "::-webkit-scrollbar", "scrollbar-color", "button:disabled",
                       ".plist-search", ".case-editing", "input::placeholder"):
            self.assertIn(marker, css)

        _status, js = self._raw_get("/app.js")
        for marker in ("problem-search", "btn-delete-problem", "deleteProblem",
                       "startEditCase", "saveCaseEdit", "caseEditing",
                       "PROTECTED_PROBLEMS"):
            self.assertIn(marker, js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
