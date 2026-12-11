# -*- coding: utf-8 -*-
r"""前端题面渲染（Markdown + 数学公式）的静态契约测试。

只读 web/ 下的静态资源，不碰 problems/、不写任何题目题解。

重点覆盖：
  * web/math.js 存在、被 index.html 先行加载、后端能正确吐出；
  * 公式引擎零 innerHTML、零外部 CDN；
  * OJ 高频 LaTeX 符号映射表完整（\le / \ge / \frac / \sqrt / \sum / ^ / _ / $$ 等）；
  * 代码块与行内代码里的 $ 不会被误判成公式；
  * Markdown 渲染器同样是纯 DOM，且支持标题 / 表格 / 有序无序列表 / 引用 / 粗斜体；
  * 编辑器覆盖层的像素对齐加固、题面「编辑 / 实时预览」开关、样例一键复制按钮。

本机没有 node，所以用 Python 做静态契约校验 + 一个轻量的 JS 括号配平扫描器。

运行：
    C:\msys64\ucrt64\bin\python.exe -W error::ResourceWarning -m unittest discover -s tests -v
"""
from __future__ import annotations

import re
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server  # noqa: E402

WEB = ROOT / "web"
MATH_JS = WEB / "math.js"
APP_JS = WEB / "app.js"
INDEX_HTML = WEB / "index.html"
STYLE_CSS = WEB / "style.css"


# --------------------------------------------------------------------------
# 轻量 JS 扫描：剥掉注释 / 字符串 / 模板 / 正则字面量，只留代码骨架
# --------------------------------------------------------------------------

_REGEX_PREV_CHARS = set("({[,=:;!&|?+-*%<>~^\n")
_REGEX_PREV_WORDS = {
    "return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "case", "do",
}


def _skip_quoted(src: str, i: int, quote: str) -> int:
    n = len(src)
    i += 1
    while i < n:
        c = src[i]
        if c == "\\":
            i += 2
            continue
        if c == quote:
            return i + 1
        if c == "\n":
            return i
        i += 1
    return i


def _skip_template(src: str, i: int) -> int:
    n = len(src)
    i += 1
    while i < n:
        c = src[i]
        if c == "\\":
            i += 2
            continue
        if c == "`":
            return i + 1
        if c == "$" and i + 1 < n and src[i + 1] == "{":
            depth = 1
            i += 2
            while i < n and depth:
                ch = src[i]
                if ch in "\"'":
                    i = _skip_quoted(src, i, ch)
                    continue
                if ch == "`":
                    i = _skip_template(src, i)
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                i += 1
            continue
        i += 1
    return i


def _skip_regex(src: str, i: int) -> int:
    n = len(src)
    i += 1
    in_class = False
    while i < n:
        c = src[i]
        if c == "\\":
            i += 2
            continue
        if c == "\n":
            return i
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            i += 1
            while i < n and src[i].isalpha():
                i += 1
            return i
        i += 1
    return i


def js_skeleton(src: str) -> str:
    """去掉注释、字符串、模板、正则字面量后的 JS 骨架。"""
    out = []
    i = 0
    n = len(src)
    prev_char = ""
    prev_word = ""
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""

        if c == "/" and nxt == "/":
            j = src.find("\n", i)
            i = n if j == -1 else j
            continue
        if c == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        if c in "\"'":
            i = _skip_quoted(src, i, c)
            out.append('""')
            prev_char = '"'
            prev_word = ""
            continue
        if c == "`":
            i = _skip_template(src, i)
            out.append('""')
            prev_char = '"'
            prev_word = ""
            continue
        if c == "/":
            if prev_char in _REGEX_PREV_CHARS or prev_word in _REGEX_PREV_WORDS:
                i = _skip_regex(src, i)
                out.append("/re/")
                prev_char = "/"
                prev_word = ""
                continue

        if c.isalpha() or c in "_$":
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            word = src[i:j]
            out.append(word)
            prev_char = word[-1]
            prev_word = word
            i = j
            continue

        out.append(c)
        if not c.isspace():
            prev_char = c
            prev_word = ""
        i += 1
    return "".join(out)


def unbalanced(skeleton: str) -> str:
    """返回第一处不配平的括号描述；全部配平返回空串。"""
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for ch in skeleton:
        if ch in "([{":
            stack.append(ch)
        elif ch in ")]}":
            if not stack:
                return f"多余的 {ch}"
            if stack[-1] != pairs[ch]:
                return f"{stack[-1]} 与 {ch} 不配对"
            stack.pop()
    if stack:
        return f"未闭合的 {stack[-1]}"
    return ""


def strip_js_comments(src: str) -> str:
    """只去注释，保留字符串内容（用于「代码里不许出现 innerHTML」这类检查）。"""
    out = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            j = src.find("\n", i)
            i = n if j == -1 else j
            continue
        if c == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        if c in "\"'":
            j = _skip_quoted(src, i, c)
            out.append(src[i:j])
            i = j
            continue
        if c == "`":
            j = _skip_template(src, i)
            out.append(src[i:j])
            i = j
            continue
        out.append(c)
        i += 1
    return "".join(out)


class FrontendRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.math_js = MATH_JS.read_text(encoding="utf-8")
        cls.app_js = APP_JS.read_text(encoding="utf-8")
        cls.index_html = INDEX_HTML.read_text(encoding="utf-8")
        cls.style_css = STYLE_CSS.read_text(encoding="utf-8")

        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=30)

    def raw_get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=30) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")

    # ---------- 模块存在与加载顺序 ----------

    def test_01_math_module_served_and_loaded_first(self):
        self.assertTrue(MATH_JS.is_file(), "缺少 web/math.js")

        status, ctype, body = self.raw_get("/math.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype)
        self.assertIn("OJMath", body)

        html = self.index_html
        self.assertIn('src="/math.js"', html)
        self.assertLess(html.index('src="/math.js"'), html.index('src="/app.js"'),
                        "math.js 必须在 app.js 之前加载")
        self.assertIn("OJMath", self.app_js)

    # ---------- 零 innerHTML / 零外部 CDN ----------

    def test_02_no_innerhtml_no_cdn(self):
        for name, src in (("math.js", self.math_js), ("app.js", self.app_js)):
            code = strip_js_comments(src)
            self.assertNotIn("innerHTML", code, f"{name} 不允许使用 innerHTML")
            self.assertNotIn("outerHTML", code, f"{name} 不允许使用 outerHTML")
            self.assertNotIn("insertAdjacentHTML", code, f"{name} 不允许使用 insertAdjacentHTML")
            self.assertNotIn("document.write", code, f"{name} 不允许使用 document.write")

        # SVG 命名空间是唯一允许出现的 http:// 字面量
        for name, src in (("math.js", self.math_js), ("app.js", self.app_js)):
            code = strip_js_comments(src).replace("http://www.w3.org/2000/svg", "")
            for bad in ("http://", "https://", "unpkg.com", "jsdelivr", "cdnjs",
                        "googleapis", "cdn.", "katex", "mathjax"):
                self.assertNotIn(bad, code.lower(), f"{name} 不允许引用外部资源：{bad}")

        self.assertNotIn("http://", self.index_html)
        self.assertNotIn("https://", self.index_html)
        for bad in ("https://", "unpkg.com", "jsdelivr", "cdnjs", "googleapis"):
            self.assertNotIn(bad, self.style_css.lower())

    # ---------- 符号映射表 ----------

    def _symbol_table(self):
        start = self.math_js.index("const SYMBOLS = {")
        end = self.math_js.index("\n  };", start)
        block = self.math_js[start:end]
        table = {}
        for quoted, bare, value in re.findall(
                r"(?:'([^']+)'|([A-Za-z]+))\s*:\s*'((?:[^'\\]|\\.)*)'", block):
            table[quoted or bare] = value
        return table

    def test_03_symbol_table_complete(self):
        table = self._symbol_table()
        required = {
            # 比较与逻辑
            "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
            "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡", "sim": "∼",
            "ll": "≪", "gg": "≫", "in": "∈", "notin": "∉",
            "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩",
            "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬",
            "land": "∧", "wedge": "∧", "lor": "∨", "vee": "∨",
            # 算术与省略号
            "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓",
            "oplus": "⊕", "otimes": "⊗", "infty": "∞",
            "ldots": "…", "dots": "…", "cdots": "⋯",
            "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔",
            "Rightarrow": "⇒", "Leftrightarrow": "⇔",
            # 取整与绝对值
            "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
            # 求和与连乘
            "sum": "∑", "prod": "∏",
            # 希腊字母
            "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
            "epsilon": "ε", "varepsilon": "ϵ", "zeta": "ζ", "eta": "η",
            "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ",
            "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ",
            "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "ϕ",
            "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
            "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
            "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ",
            "Psi": "Ψ", "Omega": "Ω",
        }
        for name, char in required.items():
            self.assertIn(name, table, f"符号表缺少 \\{name}")
            self.assertEqual(table[name], char, f"\\{name} 应映射为 {char}")

        # 转义单字符：\{ \} \|
        for key, char in (("{", "{"), ("}", "}"), ("|", "‖")):
            self.assertEqual(table.get(key), char, f"转义 \\{key} 映射不对")

        # 函数名 / 大算子 / 文本样式 / 空格命令
        for name in ("gcd", "lcm", "log", "ln", "sin", "cos", "tan", "max", "min"):
            self.assertIn(f"'{name}'", self.math_js, f"缺少函数名 \\{name}")
        for name in ("sum", "prod", "int", "lim", "max", "min"):
            self.assertIn(f"'{name}'", self.math_js)
        for name in ("text", "mathrm", "mathbf", "mathcal", "mathbb"):
            self.assertIn(f"{name}:", self.math_js, f"缺少文本命令 \\{name}")
        for name in ("quad", "qquad", "thinspace"):
            self.assertIn(f"{name}:", self.math_js, f"缺少空格命令 \\{name}")

    # ---------- 结构化排版 ----------

    def test_04_structural_commands(self):
        js = self.math_js
        # \frac -> span.math-frac > span.math-num + span.math-den
        self.assertIn("name === 'frac'", js)
        self.assertIn("'math-frac'", js)
        self.assertIn("'math-num'", js)
        self.assertIn("'math-den'", js)
        # \sqrt[n]{x} -> √ + span.math-sqrt-body
        self.assertIn("name === 'sqrt'", js)
        self.assertIn("'math-sqrt-body'", js)
        self.assertIn("'math-sqrt-index'", js)
        self.assertIn("readOptionalBracket", js)
        # ^ / _ -> <sup> / <sub>
        self.assertIn("t: 'sup'", js)
        self.assertIn("t: 'sub'", js)
        self.assertIn("el(kind === 'sup' ? 'sup' : 'sub')", js)
        self.assertIn("'math-msubsup'", js)
        self.assertIn("'math-limits'", js)
        # \left / \right 剥离修饰
        self.assertIn("DELIM_SIZERS", js)
        self.assertIn("'left', 'right'", js)
        # \pmod{m} / \bmod
        self.assertIn("name === 'pmod'", js)
        self.assertIn("'math-pmod'", js)
        self.assertIn("'math-bmod'", js)
        # \mathbb{N/Z/Q/R}
        for ch in ("ℕ", "ℤ", "ℚ", "ℝ"):
            self.assertIn(ch, js)

    def test_05_math_api_and_splitting(self):
        js = self.math_js
        for fn in ("function tokenize", "function parseSeq", "function handleCommand",
                   "function readArg", "function renderMath", "function splitMath",
                   "function findInlineClose", "function hasMath",
                   "function renderTextWithMath"):
            self.assertIn(fn, js, f"math.js 缺少 {fn}")

        for api in ("SYMBOLS", "splitMath", "renderMath", "renderTextWithMath", "hasMath"):
            self.assertRegex(js, rf"\b{api}\b")

        # 四种定界符
        for marker in ("'$' && src[i + 1] === '$'", "'\\\\['", "'\\\\('"):
            self.assertIn(marker, js)

    # ---------- 代码块保护 ----------

    def test_06_code_block_protection(self):
        js = self.math_js
        # splitMath 里反引号代码片段整体跳过
        self.assertIn("if (c === '`') {", js)
        self.assertIn("src[j] !== '`' && src[j] !== '\\n'", js)
        # 孤立 $ 不误判：开定界符后 / 闭定界符前不能是空白，闭定界符后不能紧跟数字
        self.assertIn("function findInlineClose", js)
        self.assertIn("first === ' '", js)
        self.assertIn("isDigit(after)", js)

        app = self.app_js
        self.assertIn("function splitCodeSpans", app)
        self.assertIn("if (c === '`') {", app)
        # 围栏代码块正文必须走 textContent
        self.assertIn("function renderMarkdown", app)
        self.assertIn("code.textContent = body.join(", app)
        self.assertIn("seg.type === 'code'", app)
        self.assertIn("code.textContent = seg.value;", app)

    # ---------- Markdown 渲染器 ----------

    def test_07_markdown_renderer_is_pure_dom(self):
        app = self.app_js
        for fn in ("function renderMarkdown(", "function buildInlineNodes",
                   "function buildTable", "function readBlockMath",
                   "function appendEmphasis", "function renderMarkdownInto"):
            self.assertIn(fn, app, f"app.js 缺少 {fn}")

        # 标题 / 表格 / 列表 / 引用 / 分割线
        self.assertIn(r"raw.match(/^(#{1,6})\s+(.*)$/)", app)
        self.assertIn("trimmed.startsWith('|')", app)
        self.assertIn(r"raw.match(/^\s*[-*+]\s+(.*)$/)", app)
        self.assertIn(r"raw.match(/^\s*(\d+)[.)]\s+(.*)$/)", app)
        self.assertIn(r"raw.match(/^\s*>\s?(.*)$/)", app)
        self.assertIn("document.createElement('hr')", app)
        self.assertIn("openList('ul')", app)
        self.assertIn("openList('ol')", app)

        # 粗体 / 斜体：只认 *，下划线不当强调，避免误伤 a_b_c
        self.assertIn("str.startsWith('**', i)", app)
        self.assertIn("document.createElement('strong')", app)
        self.assertIn("document.createElement('em')", app)
        self.assertNotIn("__", strip_js_comments(app).split("function appendEmphasis")[1][:400])

        # 渲染入口不再拼 HTML 字符串
        self.assertNotIn("mdToHtml", app)
        self.assertNotIn("escapeHtml", app)

    # ---------- 语法健全（括号配平） ----------

    def test_08_js_syntax_sanity(self):
        # 扫描器自检：必须能抓到不配平
        self.assertNotEqual(unbalanced(js_skeleton("function f() { return (1; }")), "")
        self.assertEqual(unbalanced(js_skeleton("const a = '}'; function f() { return 1; }")), "")

        for name, src in (("math.js", self.math_js), ("app.js", self.app_js)):
            problem = unbalanced(js_skeleton(src))
            self.assertEqual(problem, "", f"{name} 括号不配平：{problem}")

    # ---------- 样式契约 ----------

    def test_09_css_contract(self):
        css = self.style_css
        for marker in (".math-frac", ".math-num", ".math-den", ".math-sqrt-body",
                       ".math-sqrt-index", ".math-msubsup", ".math-limits",
                       ".math-var", ".math-digit", ".math-rel", ".math-bin",
                       ".math-space-thin", ".math-space-quad", ".math-opname",
                       ".math-text", ".math-rm", ".math-bf", ".math-cal", ".math-bb",
                       ".math-block", ".math-inline", ".math-overline", ".math-underline"):
            self.assertIn(marker, css, f"style.css 缺少 {marker}")

        # 衬线斜体字体栈
        self.assertIn('"Cambria Math"', css)
        self.assertIn('"Latin Modern Math"', css)
        self.assertIn('"Times New Roman"', css)
        self.assertIn("Georgia", css)
        self.assertRegex(css, r"\.math-var[^{]*\{[^}]*font-style:\s*italic")

        # 深 / 浅两套主题都定义了文字色，公式继承之
        self.assertIn('html[data-theme="dark"]', css)
        self.assertIn('html[data-theme="light"]', css)

        # 复制按钮 / 预览区 / 分段开关
        for marker in (".copy-btn", ".sample-col-head", ".stmt-preview", ".seg-switch", ".seg-btn"):
            self.assertIn(marker, css)

    # ---------- 编辑器覆盖层对齐 ----------

    def test_10_editor_overlay_alignment(self):
        app = self.app_js
        self.assertIn("measure()", app)
        self.assertIn("this.lineH", app)
        self.assertIn("this.padTop", app)
        self.assertIn("getComputedStyle(this.ta)", app)
        self.assertIn("devicePixelRatio", app)
        self.assertIn("Math.round(ta.scrollLeft * dpr) / dpr", app)
        self.assertIn("window.addEventListener('resize', remeasure)", app)

        css = self.style_css
        self.assertIn("font-variant-ligatures: none", css)
        self.assertIn("font-feature-settings", css)
        self.assertIn("--ed-pad-top", css)
        self.assertIn("--ed-pad-left", css)

    # ---------- 题面编辑 / 实时预览 ----------

    def test_11_statement_preview_toggle(self):
        html = self.index_html
        for marker in ('id="btn-stmt-edit"', 'id="btn-stmt-preview"',
                       'id="statement-preview"', 'id="np-preview-toggle"',
                       'id="np-preview"'):
            self.assertIn(marker, html)

        app = self.app_js
        self.assertIn("function setStatementPreview", app)
        self.assertIn("function setNewProblemPreview", app)
        self.assertIn("$('#btn-stmt-preview').addEventListener('click'", app)
        self.assertIn("$('#statement-text').addEventListener('input'", app)
        self.assertIn("$('#np-statement').addEventListener('input'", app)

    # ---------- 样例一键复制 ----------

    def test_12_sample_copy_buttons(self):
        app = self.app_js
        self.assertIn("async function copyText", app)
        self.assertIn("function copyWithFeedback", app)
        self.assertIn("function sampleColumn", app)
        self.assertIn("copy-btn", app)
        self.assertIn("navigator.clipboard", app)


if __name__ == "__main__":
    unittest.main()
