# -*- coding: utf-8 -*-
r"""分屏 / 半屏布局与免鼠标快捷键的静态契约测试。

只读 web/ 下的静态资源，不碰 problems/、不写任何题目题解。

重点覆盖：
  * 可拖拽分栏调节器（左右 col-resize / 上下 row-resize）与 localStorage 持久化、双击复位；
  * 底部控制台 Tab 化（自测输入 / 评测结果 / 我的提交）+ 折叠 + 判题状态小徽章；
  * 自测运行 / 提交评测时自动展开控制台并切到「评测结果」；
  * 窄屏（<= 1100px）分屏模式切换与吸顶工具栏；
  * 全套免挪鼠标快捷键绑定；
  * 零 CDN、零 innerHTML、零硬编码绝对路径。

本机没有 node，所以用 Python 做静态契约校验（复用 test_frontend_render 里的 JS 扫描器）。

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
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import server  # noqa: E402
from test_frontend_render import js_skeleton, strip_js_comments, unbalanced  # noqa: E402

WEB = ROOT / "web"
APP_JS = WEB / "app.js"
INDEX_HTML = WEB / "index.html"
STYLE_CSS = WEB / "style.css"


class SplitLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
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
            return resp.status, resp.read().decode("utf-8")

    def console_block(self, scope):
        """取出某个底部控制台从 <div class="console" ...> 到 </div> 之前的片段。"""
        start = self.index_html.index(f'id="{scope}-console"')
        return self.index_html[start:start + 3000]

    # ---------- 静态资源可访问 ----------

    def test_01_assets_served(self):
        for path in ("/", "/app.js", "/style.css"):
            status, body = self.raw_get(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(body)

    # ---------- 分栏拖拽器 + 持久化 ----------

    def test_02_resizers_exist_and_persist(self):
        html = self.index_html
        for marker in ('id="practice-splitter"', 'id="contest-splitter"',
                       'id="practice-hsplitter"', 'id="contest-hsplitter"',
                       'class="hsplitter"'):
            self.assertIn(marker, html, f"index.html 缺少 {marker}")

        js = self.app_js
        self.assertIn("function initSplitter(", js)
        self.assertIn("function initRowResizer(scope)", js)
        # 左右：拖拽 + 夹取 + 持久化 + 双击复位
        self.assertIn("document.body.style.cursor = 'col-resize'", js)
        self.assertIn("Math.min(75, Math.max(25,", js)
        self.assertIn("writeStore(storageKey, Math.round(lastPct))", js)
        self.assertIn("splitter.addEventListener('dblclick'", js)
        self.assertIn("container.style.gridTemplateColumns = ''", js)
        self.assertIn("dropStore(storageKey)", js)
        # 上下：拖拽 + 夹取 + 持久化 + 双击复位
        self.assertIn("document.body.style.cursor = 'row-resize'", js)
        self.assertIn("'oj_editor_ratio_' + scope", js)
        self.assertIn("writeStore(key, ratio.toFixed(3))", js)
        self.assertIn("bar.addEventListener('dblclick'", js)
        self.assertIn("ratio = DEFAULT_EDITOR_RATIO", js)
        self.assertIn("dropStore(key)", js)
        # 比例存盘 + 窗口变化时重新换算
        self.assertIn("new ResizeObserver(applyRatio).observe(work)", js)
        self.assertIn("window.addEventListener('resize', applyRatio)", js)

        # 持久化 key 必须真的落到 localStorage
        self.assertIn("'oj_split_practice'", js)
        self.assertIn("'oj_split_contest'", js)
        self.assertIn("function readStore", js)
        self.assertIn("localStorage.getItem(key)", js)
        self.assertIn("function writeStore", js)
        self.assertIn("localStorage.setItem(key", js)

        css = self.style_css
        self.assertIn("cursor: col-resize", css)
        self.assertIn("cursor: row-resize", css)
        # hover / 拖拽中都要高亮
        self.assertIn(".splitter:hover::after", css)
        self.assertIn(".splitter.dragging::after", css)
        self.assertIn(".hsplitter:hover::after", css)
        self.assertIn(".hsplitter.dragging::after", css)

    def test_03_resizers_keep_overlay_in_sync(self):
        js = self.app_js
        self.assertIn("function remeasureEditors()", js)
        self.assertIn("ed.measure(); ed.refresh();", js)
        # 拖拽 / 折叠 / 切 Tab / 切布局之后都要重新同步
        self.assertGreaterEqual(js.count("remeasureEditors()"), 8)
        self.assertIn("function initEditorResizeObserver()", js)
        self.assertIn("typeof ResizeObserver !== 'function'", js)
        self.assertIn("ro.observe(el)", js)
        self.assertIn("window.addEventListener('resize', remeasure)", js)

    # ---------- 底部控制台：Tab + 折叠 + 徽章 ----------

    def test_04_console_tabs_and_collapse(self):
        html = self.index_html
        for scope in ("practice", "contest"):
            block = self.console_block(scope)
            self.assertIn('class="console-tabs"', block)
            self.assertIn("console-toggle", block)
            for tab in ("stdin", "result", "history"):
                self.assertIn(f'data-tab="{tab}"', block, f"{scope} 控制台缺少 {tab} Tab")
                self.assertIn(f'data-pane="{tab}"', block, f"{scope} 控制台缺少 {tab} 面板")
            # 判题状态小徽章
            self.assertIn(f'id="{scope}-verdict-dot"', block)

        js = self.app_js
        for fn in ("function setConsoleTab(scope, tab, silent)",
                   "function setConsoleCollapsed(scope, collapsed, silent)",
                   "function toggleConsole(scope)",
                   "function initConsoles()"):
            self.assertIn(fn, js, f"app.js 缺少 {fn}")
        self.assertIn("const CONSOLE_TABS = ['stdin', 'result', 'history']", js)
        self.assertIn("'oj_console_tab_' + scope", js)
        self.assertIn("'oj_console_collapsed_' + scope", js)
        self.assertIn("box.classList.toggle('collapsed', on)", js)

        css = self.style_css
        for marker in (".console {", ".console-head", ".console-tabs", ".console-tab",
                       ".console-body", ".console.collapsed .console-body"):
            self.assertIn(marker, css, f"style.css 缺少 {marker}")

    def test_05_auto_switch_to_result_tab(self):
        js = self.app_js
        self.assertIn("function focusResultTab(scope)", js)
        self.assertIn("setConsoleCollapsed(scope, false)", js)
        self.assertIn("setConsoleTab(scope, 'result')", js)
        # 自测运行 / 提交评测都要自动展开并切到「评测结果」
        self.assertIn("focusResultTab(mode)", js)
        self.assertIn("focusResultTab('practice')", js)
        self.assertIn("focusResultTab('contest')", js)
        # 填样例时切回「自测输入」，否则用户看不到数据已经填好
        self.assertIn("function focusStdinTab(scope)", js)
        self.assertIn("focusStdinTab('practice')", js)

    def test_06_verdict_dot(self):
        js = self.app_js
        self.assertIn("function setVerdictDot(scope, verdict)", js)
        self.assertIn("dot.className = 'verdict-dot'", js)
        self.assertIn("verdictClass(verdict)", js)
        # renderSubmission 每次渲染都要刷新徽章
        render = re.search(r"function renderSubmission\(.*?\n}\n", js, re.S)
        self.assertIsNotNone(render, "找不到 renderSubmission")
        self.assertIn("setVerdictDot(", render.group(0))

        css = self.style_css
        self.assertIn(".verdict-dot", css)
        for v in ("v-ac", "v-wa", "v-tle", "v-re", "v-ce"):
            self.assertIn(f".verdict-dot.{v}", css, f"徽章缺少 {v} 配色")

    # ---------- 窄屏 / 半屏 ----------

    def test_07_narrow_split_modes(self):
        html = self.index_html
        self.assertIn('data-layout="all"', html)
        self.assertIn('class="layout-switch"', html)
        for mode in ("statement", "focus", "all"):
            self.assertIn(f'data-layout="{mode}"', html, f"缺少 {mode} 布局按钮")
        self.assertIn('class="mini stmt-toggle"', html)
        self.assertIn('class="pane pane--stmt"', html)
        self.assertIn('class="pane pane--work"', html)

        js = self.app_js
        self.assertIn("const NARROW_MAX = 1100", js)
        self.assertIn("const isNarrow = () => window.innerWidth <= NARROW_MAX", js)
        self.assertIn("const LAYOUTS = ['all', 'focus', 'statement']", js)
        for fn in ("function applyLayout(mode)", "function setLayout(mode, silent)",
                   "function toggleFocusLayout()", "function initLayout()"):
            self.assertIn(fn, js, f"app.js 缺少 {fn}")
        # 持久化 + 未手动选择时窄屏默认折叠题面
        self.assertIn("const LAYOUT_KEY = 'oj_layout'", js)
        self.assertIn("setLayout(layoutPinned ? saved : (isNarrow() ? 'focus' : 'all'), true)", js)
        self.assertIn("if (!layoutPinned) applyLayout(isNarrow() ? 'focus' : 'all');", js)

        css = self.style_css
        self.assertIn("@media (max-width: 1100px)", css)
        self.assertIn(".split[data-layout=\"focus\"]", css)
        self.assertIn(".split[data-layout=\"statement\"]", css)
        # 窄屏 focus：题面折成单行标题条
        self.assertIn(".split[data-layout=\"focus\"] > .pane--stmt > *:not(.statement-head)",
                      css)

    def test_08_sticky_toolbar(self):
        css = self.style_css
        self.assertIn(".pane > .code-toolbar", css)
        self.assertRegex(css, r"\.pane > \.code-toolbar \{[^}]*position:\s*sticky")
        self.assertRegex(css, r"\.pane > \.code-toolbar \{[^}]*top:\s*var\(--topbar-h")
        # 工具栏高度由 JS 实测后写进 CSS 变量，避免被吸顶的顶栏盖住
        self.assertIn("function syncTopbarHeight()", self.app_js)
        self.assertIn("setProperty('--topbar-h'", self.app_js)

        html = self.index_html
        self.assertIn('class="pane-head code-toolbar" id="practice-toolbar"', html)
        self.assertIn('class="pane-head code-toolbar" id="contest-toolbar"', html)

    # ---------- 快捷键 ----------

    def test_09_hotkeys(self):
        js = self.app_js
        self.assertIn("function initHotkeys()", js)
        self.assertIn("window.addEventListener('keydown'", js)
        # Ctrl+Enter 自测 / Ctrl+Shift+Enter 提交
        self.assertIn("function triggerRun(scope)", js)
        self.assertIn("function triggerSubmit(scope)", js)
        self.assertIn("if (e.shiftKey) triggerSubmit(scope);", js)
        self.assertIn("else triggerRun(scope);", js)
        # 编辑器自己已经处理过，页面级监听必须让路，避免一次按键跑两遍
        self.assertIn("e.target.closest('.code-area')", js)
        self.assertIn("if (inCode) return;", js)
        # 防重复连点
        self.assertIn("let lastHotkeyAt = 0;", js)
        self.assertIn("if (now - lastHotkeyAt < 250) return;", js)
        # Alt+Z / Alt+J / Alt+1 2 3
        self.assertIn("code === 'KeyZ'", js)
        self.assertIn("toggleFocusLayout();", js)
        self.assertIn("code === 'KeyJ'", js)
        self.assertIn("toggleConsole(scope);", js)
        self.assertIn("/^Digit[123]$/.test(code)", js)
        self.assertIn("CONSOLE_TABS[Number(digit) - 1]", js)

    def test_10_shortcut_hint_popover(self):
        html = self.index_html
        self.assertIn('class="shortcut-hint"', html)
        self.assertIn('class="mini shortcut-btn"', html)
        self.assertIn('class="shortcut-popover"', html)
        for keys in ("<kbd>Ctrl</kbd><kbd>Enter</kbd>",
                     "<kbd>Ctrl</kbd><kbd>Shift</kbd><kbd>Enter</kbd>",
                     "<kbd>Alt</kbd><kbd>Z</kbd>",
                     "<kbd>Alt</kbd><kbd>J</kbd>",
                     "<kbd>Alt</kbd><kbd>1</kbd><kbd>2</kbd><kbd>3</kbd>"):
            self.assertIn(keys, html, f"快捷键气泡缺少 {keys}")

        js = self.app_js
        self.assertIn("function initShortcutHints()", js)
        self.assertIn("wrap.classList.toggle('open')", js)

        css = self.style_css
        self.assertIn(".shortcut-popover", css)
        self.assertIn(".shortcut-hint.open .shortcut-popover", css)
        self.assertIn("kbd {", css)

    # ---------- 主题对比度 ----------

    def test_11_theme_contrast_tokens(self):
        css = self.style_css
        # 分隔条 / Tab / 折叠条 / 快捷键气泡只用主题变量，深浅两套主题下都有定义
        block = css[css.index("/* ==================== 底部控制台"):css.index("/* ==================== 分屏模式切换")]
        for var in ("var(--panel)", "var(--panel-2)", "var(--line)", "var(--muted)",
                    "var(--text)", "var(--accent)"):
            self.assertIn(var, block, f"控制台样式缺少主题变量 {var}")
        self.assertIn("var(--line)", css[css.index(".splitter::after"):css.index(".splitter::after") + 400])
        self.assertIn('html[data-theme="dark"]', css)
        self.assertIn('html[data-theme="light"]', css)

    # ---------- 零 CDN / 零 innerHTML / 零绝对路径 ----------

    def test_12_no_cdn_no_innerhtml(self):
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

        # 零硬编码绝对路径
        for name, src in (("app.js", self.app_js), ("index.html", self.index_html),
                          ("style.css", self.style_css)):
            for bad in ("D:\\", "D:/", "C:\\Users", "C:/Users"):
                self.assertNotIn(bad, src, f"{name} 不允许硬编码绝对路径：{bad}")

    def test_13_js_syntax_sanity(self):
        problem = unbalanced(js_skeleton(self.app_js))
        self.assertEqual(problem, "", f"app.js 括号不配平：{problem}")

    # ---------- 旧纵向堆叠结构确实没了 ----------

    def test_14_no_stacked_panels_left(self):
        html = self.index_html
        self.assertNotIn('id="contest-selftest"', html)
        self.assertNotIn("selftest-fold", html)
        self.assertNotIn("selftest-fold", self.style_css)
        self.assertNotIn("$('#contest-selftest')", self.app_js)
        # 自测输入 / 评测结果 / 我的提交都在控制台里
        block = self.console_block("practice")
        for marker in ('id="stdin-practice"', 'id="run-result"', 'id="practice-result"',
                       'id="practice-history"'):
            self.assertIn(marker, block, f"练习控制台缺少 {marker}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
