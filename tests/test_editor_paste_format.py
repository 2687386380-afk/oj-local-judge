# -*- coding: utf-8 -*-
r"""编辑器「复制粘贴 / 转移代码」缩进错位修复的契约 + 逻辑测试。

只读 web/ 下的静态资源，不碰 problems/、不写任何题目题解。

覆盖：
  * 粘贴清洗（\r\n / \t / NBSP / 零宽 / 全角空格）与多行粘贴缩进对齐契约；
  * formatCppIndent 逻辑正确性（嵌套 if/for、} / else、#include、字符串里的 "{"、
    注释里的 // }、public: / case 标签、混乱缩进一键恢复整齐）；
  * 「整理缩进」/「复制代码」按钮与 Shift+Alt+F 快捷键契约；
  * tab-size: 4 与覆盖层 user-select: none 的 CSS 契约；
  * 零 CDN、零 innerHTML、零硬编码绝对路径。

逻辑部分用无头 Chrome 真正跑 app.js 里那段纯函数（夹在两个标记注释之间），
找不到 Chrome 时相关用例自动 skip，静态契约用例照常执行。

运行：
    C:\msys64\ucrt64\bin\python.exe -W error::ResourceWarning -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_frontend_render import js_skeleton, strip_js_comments, unbalanced  # noqa: E402

WEB = ROOT / "web"
APP_JS = WEB / "app.js"
INDEX_HTML = WEB / "index.html"
STYLE_CSS = WEB / "style.css"

PURE_START = "/* ==================== 粘贴 / 复制 / 缩进规范化（纯函数，零 DOM 依赖） ==================== */"
PURE_END = "/* ==================== 粘贴 / 复制 / 缩进规范化 结束 ==================== */"


def find_browser() -> str | None:
    """按常见位置找 Chrome / Chromium / Edge，全部用环境变量拼，不写死盘符。"""
    env = os.environ.get("OJ_CHROME") or os.environ.get("CHROME_PATH")
    if env and Path(env).is_file():
        return env

    bases = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
             os.environ.get("LOCALAPPDATA")]
    relatives = [
        "Google/Chrome/Application/chrome.exe",
        "Chromium/Application/chrome.exe",
        "Microsoft/Edge/Application/msedge.exe",
    ]
    for base in bases:
        if not base:
            continue
        for rel in relatives:
            cand = Path(base) / rel
            if cand.is_file():
                return str(cand)

    for name in ("chrome", "chromium", "chromium-browser", "google-chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


BROWSER = find_browser()


def css_rule(css: str, selector: str) -> str:
    """取出行首 `selector { ... }` 的声明正文（避免误匹配 `.code-area, .code-hl` 这种合并选择器）。"""
    m = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return m.group(1) if m else ""


def js_call(fn: str, *args: str) -> str:
    """把 Python 字符串安全地拼成 `fn("...")` 形式的 JS 调用。"""
    return fn + "(" + ", ".join(json.dumps(a) for a in args) + ")"


class EditorPasteFormatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_js = APP_JS.read_text(encoding="utf-8")
        cls.index_html = INDEX_HTML.read_text(encoding="utf-8")
        cls.style_css = STYLE_CSS.read_text(encoding="utf-8")
        cls._results = None

    # ------------------------------------------------------------------
    # 无头 Chrome 执行 app.js 里的纯函数
    # ------------------------------------------------------------------

    def pure_block(self) -> str:
        self.assertIn(PURE_START, self.app_js, "app.js 缺少纯函数段起点标记")
        self.assertIn(PURE_END, self.app_js, "app.js 缺少纯函数段终点标记")
        return self.app_js[self.app_js.index(PURE_START):self.app_js.index(PURE_END)]

    def run_js_cases(self, cases) -> dict:
        """cases: [(name, js_expr, expected)] -> {name: actual}"""
        entries = ",\n".join(
            "[%s, function () { return %s; }]" % (json.dumps(name), expr)
            for name, expr, _ in cases
        )
        html = (
            "<!doctype html><meta charset=\"utf-8\"><pre id=\"out\"></pre><script>\n"
            + self.pure_block()
            + "\nconst __cases = [\n" + entries + "\n];\n"
            "const R = {};\n"
            "for (const [k, fn] of __cases) {\n"
            "  try { R[k] = fn(); } catch (err) { R[k] = '__ERR__' + err.message; }\n"
            "}\n"
            "document.getElementById('out').textContent ="
            " encodeURIComponent(JSON.stringify(R));\n"
            "</script>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "harness.html"
            page.write_text(html, encoding="utf-8")
            profile = Path(tmp) / "profile"
            cmd = [
                BROWSER,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--no-first-run",
                "--user-data-dir=" + str(profile),
                "--dump-dom",
                page.as_uri(),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=180)
        m = re.search(r'<pre id="out">(.*?)</pre>', proc.stdout or "", re.S)
        self.assertIsNotNone(m, f"无头 Chrome 没有吐回结果：\n{proc.stdout[:2000]}\n{proc.stderr[:2000]}")
        return json.loads(urllib.parse.unquote(m.group(1)))

    def assert_js_cases(self, cases):
        if not BROWSER:
            self.skipTest("本机没有 Chrome / Chromium / Edge，跳过 JS 逻辑校验")
        got = self.run_js_cases(cases)
        for name, _expr, expected in cases:
            self.assertEqual(got.get(name), expected, f"用例 {name} 结果不对")

    # ------------------------------------------------------------------
    # 1. 粘贴清洗
    # ------------------------------------------------------------------

    def test_01_sanitize_whitespace(self):
        self.assert_js_cases([
            ("crlf", js_call("sanitizeWhitespace", "a\r\nb\rc"), "a\nb\nc"),
            ("tab_to_4_spaces", js_call("sanitizeWhitespace", "a\tb"), "a    b"),
            ("nbsp", js_call("sanitizeWhitespace", "a\u00a0b"), "a b"),
            ("unicode_spaces", js_call("sanitizeWhitespace", "a\u2002b\u200ac"), "a b c"),
            ("zero_width", js_call("sanitizeWhitespace", "a\u200b\u200c\u200d\ufeffb"), "ab"),
            ("ideographic_leading", js_call("sanitizeWhitespace", "\u3000\u3000int x;"),
             "  int x;"),
            ("ideographic_inside_literal",
             js_call("sanitizeWhitespace", 'cout << "\u3000";'), 'cout << "\u3000";'),
        ])

    # ------------------------------------------------------------------
    # 2. 多行粘贴对齐
    # ------------------------------------------------------------------

    def test_02_paste_alignment(self):
        base = "void f() {\n    "
        two_space = "f() {\n  "
        tabbed = "f() {\n\t"
        self.assert_js_cases([
            ("single_line_untouched",
             js_call("buildPasteText", "int a;", "", "0"), "int a;"),
            ("dedent_at_line_start",
             js_call("buildPasteText", "    int a;\n    int b;", "", "0"),
             "int a;\nint b;"),
            ("align_with_base_indent",
             js_call("buildPasteText", "        if (x) {\n            y();\n        }",
                     base, str(len(base))),
             "if (x) {\n        y();\n    }"),
            ("mid_code_not_realigned",
             js_call("buildPasteText", "    a();\n    b();", "int x = ", "8"),
             "    a();\n    b();"),
            ("blank_lines_get_no_indent",
             js_call("buildPasteText", "  a;\n\n  b;", two_space, str(len(two_space))),
             "a;\n\n  b;"),
            ("base_indent_tab_expanded",
             js_call("buildPasteText", "  a;\n  b;", tabbed, str(len(tabbed))),
             "a;\n    b;"),
            ("dirty_line_endings_cleaned",
             js_call("buildPasteText", "a();\r\n\tb();", "", "0"), "a();\n    b();"),
            ("no_meaningful_line",
             js_call("buildPasteText", "\n\n", "", "0"), "\n\n"),
        ])

    # ------------------------------------------------------------------
    # 3. formatCppIndent
    # ------------------------------------------------------------------

    def test_03_format_cpp_indent(self):
        messy = (
            "#include<bits/stdc++.h>\n"
            "using namespace std;\n"
            "int main(){\n"
            "int n;\n"
            "if(n>0){\n"
            "for(int i=0;i<n;i++){\n"
            "cout<<i<<\"{\"<<endl;   // }\n"
            "}\n"
            "}else{\n"
            "return 0;\n"
            "}\n"
            "}\n"
        )
        tidy = (
            "#include<bits/stdc++.h>\n"
            "using namespace std;\n"
            "int main(){\n"
            "    int n;\n"
            "    if(n>0){\n"
            "        for(int i=0;i<n;i++){\n"
            "            cout<<i<<\"{\"<<endl;   // }\n"
            "        }\n"
            "    }else{\n"
            "        return 0;\n"
            "    }\n"
            "}\n"
        )
        self.assert_js_cases([
            ("messy_to_tidy", js_call("formatCppIndent", messy), tidy),
            ("class_access_labels",
             js_call("formatCppIndent",
                     "class A{\npublic:\nint x;\nprivate:\nvoid f(){\n}\n};\n"),
             "class A{\npublic:\n    int x;\nprivate:\n    void f(){\n    }\n};\n"),
            ("switch_case_labels",
             js_call("formatCppIndent",
                     "switch(x){\ncase 1:\nf();\nbreak;\ndefault:\ng();\n}\n"),
             "switch(x){\ncase 1:\n    f();\n    break;\ndefault:\n    g();\n}\n"),
            ("block_comment_braces_ignored",
             js_call("formatCppIndent", "/*\n{ }\n*/\nint a;\n"),
             "/*\n{ }\n*/\nint a;\n"),
            ("char_literal_brace_ignored",
             js_call("formatCppIndent", "void f(){\nchar c = '}';\n}\n"),
             "void f(){\n    char c = '}';\n}\n"),
            ("string_brace_ignored",
             js_call("formatCppIndent", 'void f(){\ncout << "{" << endl;\n}\n'),
             'void f(){\n    cout << "{" << endl;\n}\n'),
            ("line_comment_brace_ignored",
             js_call("formatCppIndent", "void f(){\nint a; // }\n}\n"),
             "void f(){\n    int a; // }\n}\n"),
            ("tabs_and_trailing_spaces",
             js_call("formatCppIndent", "int main(){\t\n  int a;   \n}"),
             "int main(){\n    int a;\n}"),
            ("preprocessor_stays_flat",
             js_call("formatCppIndent", "void f(){\n#define X 1\nint a;\n}\n"),
             "void f(){\n#define X 1\n    int a;\n}\n"),
            ("idempotent",
             "%s === formatCppIndent(%s)" % (js_call("formatCppIndent", tidy),
                                             json.dumps(tidy)),
             True),
            ("empty", js_call("formatCppIndent", ""), ""),
        ])

    # ------------------------------------------------------------------
    # 4. 一键复制前的干净化
    # ------------------------------------------------------------------

    def test_04_clean_code_for_copy(self):
        self.assert_js_cases([
            ("normalise", js_call("cleanCodeForCopy", "int a;\r\n\tint b;  \n\n"),
             "int a;\n    int b;"),
            ("drop_zero_width", js_call("cleanCodeForCopy", "int\u200b a;"), "int a;"),
        ])

    # ------------------------------------------------------------------
    # 5. 静态契约：粘贴 / 按钮 / 快捷键
    # ------------------------------------------------------------------

    def test_05_paste_binding_contract(self):
        js = self.app_js
        self.assertIn("ta.addEventListener('paste', (e) => this.onPaste(e));", js)
        self.assertIn("onPaste(e) {", js)
        self.assertIn("cd.getData('text/plain')", js)
        self.assertIn("e.preventDefault();", js)
        self.assertIn("buildPasteText(raw, ta.value, ta.selectionStart)", js)
        self.assertIn("this.replaceRange(ta.selectionStart, ta.selectionEnd, text);", js)
        self.assertIn("function buildPasteText(raw, value, start)", js)
        self.assertIn("function sanitizeWhitespace(text)", js)
        self.assertIn("const commonIndent = Math.min(", js)
        self.assertIn("const baseIndent = before.replace(/\\t/g, INDENT_UNIT);", js)
        # 预处理指令 / 标签回退 / 注释与字符串掩码
        self.assertIn("function formatCppIndent(code)", js)
        self.assertIn("function maskCppLine(line, st)", js)
        self.assertIn("const CPP_ACCESS_LABEL_RE", js)
        self.assertIn("const CPP_CASE_LABEL_RE", js)

    def test_06_toolbar_buttons_and_hotkey(self):
        html = self.index_html
        for scope in ("practice", "contest"):
            self.assertIn(f'id="btn-format-{scope}"', html, f"{scope} 缺少「整理缩进」按钮")
            self.assertIn(f'id="btn-copy-{scope}"', html, f"{scope} 缺少「复制代码」按钮")
        self.assertGreaterEqual(html.count("整理缩进"), 2)
        self.assertGreaterEqual(html.count("复制代码"), 2)
        self.assertIn("<kbd>Shift</kbd><kbd>Alt</kbd><kbd>F</kbd>", html)

        js = self.app_js
        self.assertIn("['#btn-format-practice', practiceEditor]", js)
        self.assertIn("['#btn-format-contest', contestEditor]", js)
        self.assertIn("['#btn-copy-practice', practiceEditor]", js)
        self.assertIn("['#btn-copy-contest', contestEditor]", js)
        self.assertIn("editor.formatIndent();", js)
        self.assertIn("copyWithFeedback(btn, editor.cleanCode(), '复制代码')", js)
        self.assertIn("flashSaveHint('已整理缩进')", js)
        # 编辑器内（焦点在代码区）+ 页面级（焦点在别处）都要能触发
        self.assertIn("e.code === 'KeyF'", js)
        self.assertIn("code === 'KeyF'", js)
        self.assertIn("onFormat: () => flashSaveHint('已整理缩进')", js)

    # ------------------------------------------------------------------
    # 6. CSS 契约
    # ------------------------------------------------------------------

    def test_07_css_whitespace_contract(self):
        css = self.style_css
        for sel in (".code-area", ".code-hl"):
            block = css_rule(css, sel)
            self.assertTrue(block, f"style.css 缺少 {sel} 规则")
            self.assertIn("tab-size: 4", block, f"{sel} 缺少 tab-size: 4")
            self.assertIn("-moz-tab-size: 4", block, f"{sel} 缺少 -moz-tab-size: 4")
            self.assertIn("white-space: pre", block, f"{sel} 缺少 white-space: pre")

        hl = css_rule(css, ".code-hl")
        self.assertIn("user-select: none", hl)
        self.assertIn("pointer-events: none", hl)

        gutter = css_rule(css, ".editor-gutter")
        self.assertIn("user-select: none", gutter, "行号栏必须禁止选中，否则框选会带上行号")

        shared = css_rule(css, ".code-area, .code-hl")
        self.assertIn("tab-size: 4", shared)
        self.assertIn("white-space: pre", shared)

    # ------------------------------------------------------------------
    # 7. 零 CDN / 零 innerHTML / 零硬编码绝对路径 / 语法配平
    # ------------------------------------------------------------------

    def test_08_no_cdn_no_innerhtml_no_abs_path(self):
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

    def test_09_js_syntax_sanity(self):
        problem = unbalanced(js_skeleton(self.app_js))
        self.assertEqual(problem, "", f"app.js 括号不配平：{problem}")

    # ------------------------------------------------------------------
    # 8. 真浏览器端到端：CodeEditor 的 paste 事件 / formatIndent / 撤销
    # ------------------------------------------------------------------

    E2E_HARNESS = """<!doctype html><meta charset="utf-8">
<div class="editor"><div class="editor-gutter"><div class="gutter-inner" id="g"></div></div>
<div class="editor-body"><div class="current-line" id="c"></div>
<pre class="code-hl"><code id="h"></code></pre>
<textarea id="t" class="code-area"></textarea></div></div>
<div id="ac-popup" hidden></div>
<pre id="out"></pre>
<script src="__APP_JS__"></script>
<script>
const R = {};
try {
  const ed = new CodeEditor({
    textarea: '#t', gutter: '#g', current: '#c', highlight: '#h', template: 'cpp',
  });
  const ta = ed.ta;
  ta.focus();

  ta.value = 'void f() {\\n    ';
  ta.setSelectionRange(ta.value.length, ta.value.length);
  const dt = new DataTransfer();
  dt.setData('text/plain',
    '        if (x) {\\r\\n\\t\\t\\ty();\\u00a0\\u200b\\n        }');
  const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
  ta.dispatchEvent(ev);
  R.defaultPrevented = ev.defaultPrevented;
  R.afterPaste = ta.value;
  document.execCommand('undo');
  R.afterPasteUndo = ta.value;

  ta.value = 'int main(){\\nif(x){\\ncout << "{";   // }\\n}\\n}\\n';
  ta.setSelectionRange(0, 0);
  R.formatChanged = ed.formatIndent();
  R.afterFormat = ta.value;
  document.execCommand('undo');
  R.afterFormatUndo = ta.value;

  ta.value = 'int a;\\r\\n\\tint b;  \\n\\n';
  R.cleanCode = ed.cleanCode();
} catch (err) { R.error = String(err && err.stack || err); }
document.getElementById('out').textContent = encodeURIComponent(JSON.stringify(R));
</script>
"""

    def test_10_editor_paste_and_format_e2e(self):
        if not BROWSER:
            self.skipTest("本机没有 Chrome / Chromium / Edge，跳过真浏览器端到端校验")

        html = self.E2E_HARNESS.replace("__APP_JS__", APP_JS.as_uri())
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "e2e.html"
            page.write_text(html, encoding="utf-8")
            proc = subprocess.run(
                [BROWSER, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
                 "--user-data-dir=" + str(Path(tmp) / "profile"), "--dump-dom", page.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)

        m = re.search(r'<pre id="out">(.*?)</pre>', proc.stdout or "", re.S)
        self.assertIsNotNone(m, f"无头 Chrome 没有吐回结果：\n{proc.stdout[:2000]}\n{proc.stderr[:2000]}")
        got = json.loads(urllib.parse.unquote(m.group(1)))

        self.assertNotIn("error", got, f"页面脚本抛错：{got.get('error')}")
        self.assertTrue(got["defaultPrevented"], "paste 必须 preventDefault，挡住浏览器自带的富文本粘贴")
        self.assertEqual(
            got["afterPaste"],
            "void f() {\n    if (x) {\n        y(); \n    }",
            "多行粘贴必须清洗脏空白并按当前行缩进对齐",
        )
        self.assertEqual(got["afterPasteUndo"], "void f() {\n    ", "Ctrl+Z 必须一步撤销整次粘贴")

        self.assertTrue(got["formatChanged"], "formatIndent 应当返回 true")
        self.assertEqual(
            got["afterFormat"],
            'int main(){\n    if(x){\n        cout << "{";   // }\n    }\n}\n',
            "整理缩进必须忽略字符串 / 注释里的大括号",
        )
        self.assertEqual(
            got["afterFormatUndo"],
            'int main(){\nif(x){\ncout << "{";   // }\n}\n}\n',
            "Ctrl+Z 必须一步撤销整次整理缩进",
        )
        self.assertEqual(got["cleanCode"], "int a;\n    int b;")


if __name__ == "__main__":
    unittest.main(verbosity=2)
