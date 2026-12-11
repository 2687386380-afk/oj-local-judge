# oj-local-judge

> 本地 C++ 评测 · 限时机试模拟 · 可视化对拍 —— 纯 Python 标准库 + 零构建静态前端，完全离线可用。

工具只负责编译、运行、比对和统计，**不提供任何题目的参考解法**。

## 给同学的 2 步本地启动

1. 确认 g++ 与 Python 可用（见下文「环境」）；路径不对就改根目录的 `config.json`。
2. 在项目根目录执行 `C:\msys64\ucrt64\bin\python.exe server.py`，
   浏览器打开 <http://127.0.0.1:8095/>，顶部切「单题练习 / 限时机试 / 可视化对拍」。

页面右上角的「? 说明 & 反馈」里有 30 秒上手指引和全部快捷键。

### 功能一览

- **单题练习**：题面（Markdown + LaTeX 公式）渲染、样例一键填入、自测运行、提交评测、逐测例详情与并排 Diff。
- **限时机试**：选题 + 倒计时 + 提交历史 + 自动生成 `review.md` 复盘（用时、首次 AC、WA 原因分布）。
- **可视化对拍**：我的程序 vs 暴力对照 + 随机数据生成器，抓到的反例可一键沉淀成测例。
- **编译选项一键切换**：工具栏里切 `C++17` / `C++20`、开关 `-O2`，选择自动记住。
- **批量导入测例**：按 `=== IN ===` / `=== OUT ===` 一次粘贴多组，一键生成多个 `.in/.out`。
- **提交代码 Diff**：点任意一次历史提交，与当前编辑器（或上一发提交）做行级对比，绿增红删。

### 反馈与探讨

- GitHub Issues：<https://github.com/2687386380-afk/oj-local-judge/issues>
- 邮箱交流：<2687386380@qq.com>
- 作者主页：<https://zhuoyixie.com>

## 环境

| 组件 | 路径 |
| --- | --- |
| g++ | `C:\msys64\ucrt64\bin\g++.exe` |
| Python | `C:\msys64\ucrt64\bin\python.exe`（3.14，只用标准库） |

不需要 `pip install` 任何东西。路径不对就改根目录的 `config.json`。

下文命令里的 `python` 请用上面这个解释器：要么把 `C:\msys64\ucrt64\bin` 加进 PATH，
要么每次写全路径 `C:\msys64\ucrt64\bin\python.exe`。

## 与同类工具的差异

| | oj-local-judge | CPH (VS Code) | Luogu（洛谷） | Codeforces Custom Invocation | LeetCode Playground |
| --- | --- | --- | --- | --- | --- |
| 离线零依赖 | ✅ 纯标准库 + 纯静态前端 | ❌ 依赖 VS Code | ❌ 云端 | ❌ 云端 | ❌ 云端 |
| 浏览器一键抓题 | ❌ | ✅（配 Competitive Companion） | 不适用 | 不适用 | 不适用 |
| 题库 / 题解 / 社区 | ❌（刻意不做） | ❌ | ✅ | ✅ | ✅ |
| 逐测例 AC/WA/TLE/RE/CE | ✅ | ✅ | ✅ | ✅ | ✅ |
| 编译选项切换 | ✅ `c++17` / `c++20` + `-O2` | 需改配置 | 固定 | 固定 | 固定 |
| 批量导入测例 | ✅ | ❌（自动落盘） | 不适用 | 不适用 | ❌ |
| 历史代码 Diff | ✅ 行级 | ❌ | ❌ | ❌ | ❌ |
| 对拍 + 反例沉淀成测例 | ✅ | ✅（仅提示） | ❌ | ❌ | ❌ |
| 限时机试 + 复盘 | ✅ | ❌ | ✅ | ✅ | ✅ |
| 多语言 | 仅 C++ | 多种 | 多种 | 多种 | 多种 |

完整版对标（含「我们已经领先 / 我们还落后 / 真实刷题痛点」）见
[`docs/COMPETITIVE_AUDIT.md`](docs/COMPETITIVE_AUDIT.md)。

## 快捷键速查

| 快捷键 | 作用 |
| --- | --- |
| `Ctrl + Enter` | 自测运行 |
| `Ctrl + Shift + Enter` | 提交评测 |
| `Ctrl + S` | 保存草稿 |
| `Shift + Alt + F` | 整理缩进 |
| `Alt + Z` | 专注写码 / 显示题面 |
| `Alt + J` | 折叠 / 展开底部控制台 |
| `Alt + 1 / 2 / 3` | 自测输入 / 评测结果 / 我的提交 |

工具栏里的「快捷键」按钮随时能调出同一张表。

## 目录结构

```
oj-local-judge\
├── config.json          工具链路径、默认时限
├── new_problem.py       生成空题目模板（命令行）
├── judge.py             评测
├── duipai.py            对拍
├── server.py            网页工作台：单题练习 + 限时机试 + 对拍
├── ojlib.py             公共模块
├── problems\            题库：problems\<题号>\statement.md + tests\1.in / 1.out …
│   ├── demo-apb\        演示题（仅用于验证工具）
│   └── demo-sum\        演示题（仅用于验证工具）
├── selftest\            自测用样例程序与数据生成器
├── web\                 前端静态文件（index.html / style.css / app.js / math.js / help.js）
├── docs\                竞品对标与痛点审计
├── contests\            机试记录（运行后自动生成）
├── practice\            练习提交历史与代码（运行后自动生成）
├── tests\               自动化测试（unittest）
├── duipai_out\          对拍找到的反例（运行后自动生成）
└── .build\              临时编译目录（运行后自动生成，用完即清）
```

## 1. 建题目

命令行：

```bat
python new_problem.py P1001
```

会生成 `problems\P1001\statement.md` 和空的 `tests\`。接下来：

- 把你自己的题面粘贴进 `statement.md`（第一行 `# 标题` 会被用作题目名）。
- 测例放进 `tests\`，命名 `1.in` / `1.out`、`2.in` / `2.out` ……（按数字排序）。
- 需要单独设时限时，在题目目录建 `meta.json`：`{"time_limit": 2.0}`。

也可以在网页的「单题练习」页点「新建题目」，直接填题号和样例（效果等同命令行）。

题号只允许字母、数字、下划线、点、连字符；已存在的题目不会被覆盖。

## 2. 评测

```bat
python judge.py <题号> <cpp文件>
python judge.py demo-apb selftest\apb_ac.cpp
python judge.py demo-apb my.cpp --tl 2.0 --show-input
python judge.py demo-apb my.cpp --std c++20 --no-o2
```

逐个测例给出 `AC / WA / TLE / RE / CE`：

- 默认编译参数是 `g++ -std=c++17 -O2 -Wall -Wextra`；`--std` 只能取 `c++17` / `c++20`，
  `--no-o2` 关掉优化（网页工具栏里是同一组开关）。编译失败直接判 `CE` 并打印 g++ 输出；
  成功时编译警告也会保留供查看。
- `TLE` 默认 1 秒。超时后进程会被杀掉。
- `WA` 会打印第一处不一致的行号、期望输出、实际输出。
- 每个测例和整题都会记录峰值内存（KB）。
- 全部测例 `AC` 才算这题得分（`score=100`），否则得分 0，和真实机试一致。

可选参数：

| 参数 | 作用 |
| --- | --- |
| `--tl 秒` | 本次评测的时间限制 |
| `--std c++17\|c++20` | C++ 标准（白名单，其他值直接报错） |
| `--no-o2` | 不加 `-O2` |
| `--json` | 输出 JSON，方便脚本处理 |
| `--show-input` | 失败时把该测例的输入也打印出来 |

退出码：整题 `AC` 为 0，否则为 1，用法/数据错误为 2。

时限优先级：`--tl` > `problems\<题号>\meta.json` 的 `time_limit` > `config.json` 的 `time_limit` > 1.0。

### 比对规则

- 每行**行尾**的空格/制表符忽略，行首和行内空格仍然算。
- 输出末尾的空行忽略（中间的空行算）。
- 输入文件里的 `CRLF` 会先归一成 `LF` 再喂给程序，避免 Windows 换行符导致读入异常。
- 运行时间按墙钟时间计（含进程启动开销），默认 1 秒对绝大多数题目足够。

## 3. 对拍

```bat
python duipai.py <我的cpp> <暴力cpp> <数据生成器py> [次数]
python duipai.py my.cpp brute.cpp gen.py 500
```

- 数据生成器把一组输入打印到标准输出；每次运行会收到一个随机种子作为 `sys.argv[1]`，
  生成器可以用它保证可复现，也可以忽略。
- 找到**第一组**不一致的数据就停下，并保存到 `duipai_out\fail_<时间戳>\`：
  `input.txt`（输入）、`my.out` / `brute.out`（两份输出）、
  `my.stderr` / `brute.stderr`、`info.json`（第几次、种子、原因、首个不一致行）。
- 暴力程序超时或运行错误的那些数据会被跳过并计数，避免用非法数据干扰结论。
- 可选 `--tl`、`--seed`、`--quiet`。

## 4. 网页工作台

```bat
python server.py
```

然后浏览器打开 <http://127.0.0.1:8095/>（默认只监听本机，端口可用 `--port` 改，
访问日志用 `--verbose`）。页面顶部可在「单题练习 / 限时机试 / 可视化对拍」之间切换。

### 4.1 单题练习

- 左侧题目列表 / 题面（Markdown 渲染）/ 样例卡片；「填入样例」一键把样例 1 填进自测输入。
- 编辑器带行号栏、当前行高亮、编译错误行标记；支持 Tab 缩进（Shift+Tab 反缩进）、
  回车自动缩进，`Ctrl+Enter` 自测运行、`Ctrl+Shift+Enter` 提交、`Ctrl+S` 保存草稿。
- 草稿按题号存在浏览器 localStorage，刷新不丢；也可以点「导入 .cpp」直接载入本地文件。
- **编译选项**：工具栏里的下拉可切 `C++17` / `C++20`，旁边的按钮开关 `-O2`，
  选择记在 localStorage，自测、提交、对拍都会带上。
- 自测运行：自定义 stdin，返回编译输出、stdout / stderr、退出码、耗时（毫秒）、峰值内存（KB）。
- 「提交评测」直接对当前题目跑全部测例：
  - 结果徽章 AC / WA / TLE / RE / CE，摘要给出通过数、总耗时、峰值内存；
  - 测例矩阵点击可展开详情（输入 / 期望 / 实际预览、首个差异行、编译输出）;
  - WA 提供并排 Diff，可切换空白字符可视化。
- 编译输出面板里的 `文件:行:列:` 可点击，直接跳到编辑器对应行。
- 自动检测中文标点和全角括号（跳过注释与字符串），点「替换为半角」一键修正。
- 右上角按钮切换深色 / 浅色主题，选择会记住。
- **管理测例**：新增 / 就地编辑 / 删除单组测例；「批量导入」面板支持一次粘贴多组，
  每组用独占一行的 `=== IN ===` 与 `=== OUT ===` 分隔（大小写不敏感），一键生成多个 `.in/.out`。
- 提交历史存在 `practice\history.json`，代码存在 `practice\submissions\`，
  在列表里可以回看任意一次提交的代码和逐测例结果；点「对比」可与当前编辑器
  （或上一发提交）做**代码 Diff**：绿色新增、红色删除，默认只看改动及其上下文，可切「显示全部」。

### 4.2 分屏 / 半屏布局与快捷键

- **可拖拽分栏**：题面与编码区之间的竖条、编辑器与底部控制台之间的横条都能拖，
  双击恢复默认比例，比例记在 localStorage 里，刷新不丢。
- **底部控制台 Tab 化**：「自测输入 / 评测结果 / 我的提交」合成一个可折叠面板，
  「评测结果」Tab 上带最近一次判题的彩色小圆点；点「自测运行」或「提交评测」会自动展开并切到它。
- **窄屏（≤ 1100px）分屏模式**：工具栏里多出「仅看题面 / 写码+评测 / 上下全部」三档切换，
  默认把题面折成单行标题条；编码区工具栏吸顶，滚到哪都不会跑出视野。
- **免挪鼠标快捷键**：见上文「快捷键速查」，工具栏「快捷键」按钮里也有列表。

### 4.3 限时机试模拟

- 勾选题目（标准机试为 3 题；页面允许 1 题起，方便用演示题试跑），设定时长（默认 120 分钟）。
- 开始后页面顶部有倒计时；左侧题面，右侧代码框（可直接粘贴，或点「导入 .cpp」载入本地文件）。
- 机试模式**不提供样例和测试数据预览**，自测只能手动输入 stdin，和真实机试一致。
- 每题一个「提交评测」按钮，提交后立刻返回逐测例结果；提交历史里可以回看当时的代码。
- WA / TLE / RE 的提交可以在历史里手动改标原因（默认是工具自动判定的）。
- 倒计时归零自动结束并生成复盘；也可以随时点「结束比赛」提前结束。

结束后会生成 `contests\<比赛编号>\review.md`，内容包含：

- 每题用时、提交次数、首次 AC 时间、最终结果
- 每题每次提交的时间、结果、通过测例数、原因
- WA 原因分布（自动判定 + 手动标注）
- TLE / RE / CE 次数

> 用时定义：AC 的题目取首次 AC 时间；未 AC 的题目取最后一次提交时间；未提交记为 —。

提交过的代码都保存在 `contests\<比赛编号>\submissions\`。比赛记录存在磁盘上，
关掉再开 `server.py` 不会丢；刷新页面会回到进行中的那一场。旧格式的比赛记录仍可打开。

### 4.4 HTTP API

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/api/problems` | 题目列表（含测例数、时限、手动原因列表） |
| GET | `/api/problems/<题号>/statement` | 题面 Markdown |
| GET | `/api/problems/<题号>/samples` | 前 2 组测试点的输入 / 输出 |
| GET | `/api/problems/<题号>/cases` | 全部配对测例的预览 |
| GET | `/api/problems/<题号>/cases/<名>` | 某一组测例的完整输入 / 输出 |
| POST | `/api/problems` | 新建题目（与 `new_problem.py` 兼容） |
| POST | `/api/problems/<题号>/add_case` | 追加一组测例 |
| POST | `/api/problems/<题号>/cases/batch` | 批量导入测例 `{text}` |
| PUT | `/api/problems/<题号>/cases/<名>` | 就地改写一组测例 |
| DELETE | `/api/problems/<题号>/cases/<名>` | 删除一组测例 |
| POST | `/api/run_custom` | 自测运行 `{code, stdin, time_limit, std?, optimize?}`，输出截断到 64KB |
| POST | `/api/practice/submit` | 单题练习提交，写入 `practice\history.json` |
| GET | `/api/practice/history` | 练习提交历史 |
| GET | `/api/practice/submissions/<id>` | 某次练习提交的代码与逐测例结果 |
| GET | `/api/contests` | 比赛列表 |
| POST | `/api/contests` | 创建比赛 `{problem_ids, duration_minutes}` |
| GET | `/api/contests/<编号>` | 比赛状态（含服务端时间与汇总） |
| POST | `/api/contests/<编号>/submit` | 提交评测 |
| POST | `/api/contests/<编号>/tag` | 手动标注错因 |
| POST | `/api/contests/<编号>/finish` | 结束比赛并生成复盘 |
| GET | `/api/contests/<编号>/review` | 复盘 Markdown |
| GET | `/api/contests/<编号>/submissions/<id>` | 某次提交的代码与结果 |
| GET | `/api/duipai/demo` | 内置对拍示例源码 |
| POST | `/api/duipai/run` | 可视化对拍 |

编译选项（`std` / `optimize`）走白名单：`std` 只接受 `c++17` / `c++20`，
`optimize` 只接受布尔值，其余一律 400 —— 任何值都不会被拼进 g++ 命令行。

错误统一返回 400 / 404 / 500 + `{"error": "..."}`。

## 5. 演示题与自测

`problems\` 里自带 2 道 A+B 级别的演示题（`demo-apb`、`demo-sum`），只用来验证工具本身，
不涉及任何 OJ 真题。`selftest\` 里是配套的自测程序：

| 文件 | 用途 |
| --- | --- |
| `apb_ac.cpp` | demo-apb 的正确程序，预期 AC |
| `apb_wa.cpp` | 故意输出 a-b，预期 WA |
| `apb_tle.cpp` | 死循环，预期 TLE |
| `apb_re.cpp` | 以非零退出码结束，预期 RE |
| `apb_ce.cpp` | 缺头文件，预期 CE |
| `sum_ac.cpp` / `sum_wa.cpp` | demo-sum 的正确 / 故意截断成 32 位（预期 WA） |
| `sum_brute.cpp` / `sum_buggy.cpp` / `gen_sum.py` | 对拍用：暴力、带隐蔽 bug 的解法、数据生成器 |

一键自测（在项目根目录执行）：

```bat
python judge.py demo-apb selftest\apb_ac.cpp     & rem 预期 AC
python judge.py demo-apb selftest\apb_wa.cpp     & rem 预期 WA
python judge.py demo-apb selftest\apb_tle.cpp    & rem 预期 TLE
python judge.py demo-apb selftest\apb_re.cpp     & rem 预期 RE
python judge.py demo-apb selftest\apb_ce.cpp     & rem 预期 CE
python judge.py demo-sum selftest\sum_ac.cpp     & rem 预期 AC
python judge.py demo-sum selftest\sum_wa.cpp     & rem 预期 WA
python duipai.py selftest\sum_buggy.cpp selftest\sum_brute.cpp selftest\gen_sum.py 50
```

自动化测试（全部使用临时目录，不会改动仓库里的数据）：

```bat
python -W error::ResourceWarning -m unittest discover -s tests -v
```

- `tests\test_judge_edge.py`：引擎的边界测试（只测不改）。
- `tests\test_server_api.py`：HTTP API 测试（自测运行、练习提交、新建题目、比赛全流程）。
- `tests\test_competitive_upgrades.py`：编译选项白名单、批量导入测例、提交代码 Diff。

## 常见问题

- **中文乱码**：脚本启动时会把自己的输出切到 UTF-8 并把控制台代码页设成 65001。
  如果在旧版 cmd 里仍乱码，先执行 `chcp 65001`。
- **提示找不到 g++**：改 `config.json` 里的 `gpp`，或把 MSYS2 的 `bin` 加进 PATH。
- **端口被占用**：`python server.py --port 8096`。
- **提交后一直「评测中」**：编译 + 逐测例运行需要几秒，死循环类的程序每跑一个测例会耗满一个时限。
- **页面数据存哪**：草稿、主题、编译选项等偏好存在浏览器 localStorage；
  练习与比赛记录存在 `practice\` 和 `contests\`，删掉对应目录即清空。
- **注意**：提交上来的代码会被真实编译并执行，这是评测的固有前提。只在本机跑，别拿不可信的代码来试。
