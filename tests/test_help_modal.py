# -*- coding: utf-8 -*-
r"""「? 说明 & 反馈」弹窗与 README 快速上手指引的静态契约测试。

只读 web/ 与 README.md，不碰 problems/、不写任何题目题解。

重点覆盖：
  * 顶栏右侧的 `? 说明 & 反馈` 按钮与居中模态框外壳（纯 DOM，无外链）；
  * web/help.js 可被后端正确吐出、且在 app.js 之后加载；
  * 弹窗三块内容：30 秒快速上手 / 定位与声明 / 反馈与探讨；
  * 反馈入口：GitHub Issues、mailto 邮箱 + 一键复制、作者主页；
  * 关闭语义：Esc、点遮罩、关闭按钮；
  * 零 innerHTML、零外部资源、零硬编码绝对路径；
  * README 顶部的 2 步本地启动说明与反馈渠道。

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
HELP_JS = WEB / "help.js"
APP_JS = WEB / "app.js"
INDEX_HTML = WEB / "index.html"
STYLE_CSS = WEB / "style.css"
README = ROOT / "README.md"

ISSUES_URL = "https://github.com/2687386380-afk/oj-local-judge/issues"
HOME_URL = "https://zhuoyixie.com"
MAIL = "2687386380@qq.com"


class HelpModalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.help_js = HELP_JS.read_text(encoding="utf-8")
        cls.app_js = APP_JS.read_text(encoding="utf-8")
        cls.index_html = INDEX_HTML.read_text(encoding="utf-8")
        cls.style_css = STYLE_CSS.read_text(encoding="utf-8")
        cls.readme = README.read_text(encoding="utf-8")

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

    # ---------- 静态资源可访问 / 加载顺序 ----------

    def test_01_help_module_served_after_app(self):
        self.assertTrue(HELP_JS.is_file(), "缺少 web/help.js")

        status, ctype, body = self.raw_get("/help.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype)
        self.assertIn("说明", body)

        html = self.index_html
        self.assertIn('src="/help.js"', html)
        self.assertLess(html.index('src="/app.js"'), html.index('src="/help.js"'),
                        "help.js 必须在 app.js 之后加载（复用 copyWithFeedback）")
        # 复用 app.js 的复制反馈函数
        self.assertIn("async function copyWithFeedback", self.app_js)
        self.assertIn("copyWithFeedback(copyBtn", self.help_js)

    # ---------- 顶栏按钮与模态框外壳 ----------

    def test_02_topbar_button_and_modal_shell(self):
        html = self.index_html
        for marker in ('id="btn-help"', 'id="help-modal"', 'id="help-body"',
                       'id="help-close"', 'id="help-title"'):
            self.assertIn(marker, html, f"index.html 缺少 {marker}")

        self.assertIn("? 说明 &amp; 反馈", html)
        self.assertIn('class="modal-box help-box"', html)
        self.assertIn('role="dialog"', html)
        self.assertIn('aria-modal="true"', html)

        # 按钮必须在顶栏里，且排在主题切换左边
        topbar = html[html.index('<header class="topbar">'):html.index("</header>")]
        self.assertIn('id="btn-help"', topbar)
        self.assertLess(topbar.index('id="btn-help"'), topbar.index('id="btn-theme"'))

        # 模态框默认关闭，交给 JS 打开
        shell = html[html.index('id="help-modal"'):html.index('id="help-body"')]
        self.assertIn("hidden", shell)

        # index.html 里不能出现任何外链（链接全部由 help.js 用 DOM 构造）
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    # ---------- 弹窗三块内容 ----------

    def test_03_modal_content_blocks(self):
        js = self.help_js
        for marker in ("30 秒快速上手", "定位与声明", "反馈与探讨"):
            self.assertIn(marker, js, f"help.js 缺少「{marker}」")

        # 30 秒快速上手的五步
        for marker in ("建题", "编辑题面", "实时预览", "LaTeX",
                       "智能补全", "自动配对",
                       "自测", "提交", "首差异行",
                       "机试模拟", "对拍", "反例",
                       "分屏"):
            self.assertIn(marker, js, f"快速上手缺少「{marker}」")

        # 快捷键用 <kbd> 渲染
        for key in ("Ctrl", "Enter", "Shift", "Alt", "Z", "J"):
            self.assertIn(f"'{key}'", js, f"缺少快捷键 {key}")

        # 定位与声明
        for marker in ("Zhuoyi Xie", "多 Agent", "零第三方依赖", "纯本机运行", "绝不内置真题题解"):
            self.assertIn(marker, js, f"声明缺少「{marker}」")

        # 三个标题都用 DOM 构造
        self.assertIn("'help-h'", js)
        self.assertIn("'help-steps'", js)
        self.assertIn("'help-list'", js)

    # ---------- 反馈入口 ----------

    def test_04_feedback_entries(self):
        js = self.help_js
        self.assertIn(ISSUES_URL, js)
        self.assertIn(HOME_URL, js)
        self.assertIn(MAIL, js)
        self.assertIn("'mailto:' + MAIL", js, "邮箱链接必须是 mailto:2687386380@qq.com")

        # 外链一律新窗口 + noopener
        self.assertIn("noopener noreferrer", js)
        self.assertIn("'_blank'", js)

        # 一键复制邮箱
        self.assertIn("'mini help-copy'", js)
        self.assertIn("addEventListener('click'", js)

        # 除了这两个反馈链接，不允许出现别的外链
        code = strip_js_comments(js)
        urls = set(re.findall(r"https://[^\s'\"<>)]+", code))
        self.assertEqual(urls, {ISSUES_URL, HOME_URL})

    # ---------- 关闭语义 ----------

    def test_05_close_semantics(self):
        js = self.help_js
        self.assertIn("e.key === 'Escape'", js)
        self.assertIn("if (e.target === modal) close();", js)
        self.assertIn("closeBtn.addEventListener('click', close)", js)
        self.assertIn("trigger.addEventListener('click', open)", js)
        self.assertIn("modal.hidden = false;", js)
        self.assertIn("modal.hidden = true;", js)

    # ---------- 零 innerHTML / 零外部资源 ----------

    def test_06_pure_dom_no_innerhtml(self):
        code = strip_js_comments(self.help_js)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                    "eval(", "new Function"):
            self.assertNotIn(bad, code, f"help.js 不允许使用 {bad}")

        self.assertIn("document.createElement", code)
        self.assertIn("textContent", code)

        # 绝不加载外部脚本 / 样式 / 字体
        for bad in ("<script", "<link", "@import", "import(", ".src", "fetch(",
                    "XMLHttpRequest", "unpkg.com", "jsdelivr", "cdnjs", "googleapis"):
            self.assertNotIn(bad, code, f"help.js 不允许引用外部资源：{bad}")

    # ---------- 样式契约 ----------

    def test_07_css_contract(self):
        css = self.style_css
        for marker in (".help-box", ".help-body", ".help-h", ".help-p", ".help-steps",
                       ".help-list", ".help-row", ".help-label", ".help-link",
                       ".help-keys", ".help-copy", ".help-copy.copied"):
            self.assertIn(marker, css, f"style.css 缺少 {marker}")

        # 深浅两套主题都有定义，弹窗只吃主题变量
        self.assertIn('html[data-theme="dark"]', css)
        self.assertIn('html[data-theme="light"]', css)
        block = css[css.index(".help-box"):]
        for var in ("var(--panel)", "var(--text)", "var(--muted)", "var(--accent)", "var(--line)"):
            self.assertIn(var, block, f"说明弹窗样式缺少主题变量 {var}")

        # 居中模态框：复用 .modal 的 flex 居中
        self.assertIn("align-items: center", css[css.index(".modal {"):css.index(".modal-box {")])

        for bad in ("https://", "unpkg.com", "jsdelivr", "cdnjs", "googleapis"):
            self.assertNotIn(bad, css.lower())

    # ---------- 语法健全 ----------

    def test_08_js_syntax_sanity(self):
        problem = unbalanced(js_skeleton(self.help_js))
        self.assertEqual(problem, "", f"help.js 括号不配平：{problem}")

    # ---------- 零硬编码绝对路径 ----------

    def test_09_no_hardcoded_absolute_paths(self):
        for name, src in (("help.js", self.help_js), ("index.html", self.index_html),
                          ("style.css", self.style_css)):
            for bad in ("D:\\", "D:/", "C:\\Users", "C:/Users"):
                self.assertNotIn(bad, src, f"{name} 不允许硬编码绝对路径：{bad}")

    # ---------- README 快速上手 ----------

    def test_10_readme_quickstart_and_feedback(self):
        readme = self.readme
        head = readme[:readme.index("## 环境")]
        self.assertIn("给同学的 2 步本地启动", head)
        self.assertIn("server.py", head)
        self.assertIn("127.0.0.1:8095", head)
        self.assertIn(ISSUES_URL, head)
        self.assertIn(MAIL, head)
        self.assertIn("? 说明 & 反馈", head)

        # 2 步就是 2 步
        self.assertEqual(len(re.findall(r"^\d\. ", head, re.M)), 2)

        # 原有章节不能被挤掉
        for section in ("## 环境", "## 1. 建题目", "## 2. 评测", "## 3. 对拍", "## 4. 网页工作台"):
            self.assertIn(section, readme, f"README 缺少 {section}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
