# 边界测试发现的问题

> 由 `tests/test_judge_edge.py` 在 Windows 下跑出来的结果，**只记录、不修复**，交回给维护者决定谁来改。
> 测试本身不改仓库任何文件：所有源文件、测例、编译产物都在临时目录里，
> `judge` / `duipai` 的 `PROBLEMS_DIR` / `BUILD_DIR` / `OUT_DIR` 被 mock 指到临时目录。

## 怎么复现

```bat
cd D:\Projects\oj-local-judge
C:\msys64\ucrt64\bin\python.exe -m unittest discover -s tests -v
```

只跑某一条：加 `-k 用例名`，例如

```bat
C:\msys64\ucrt64\bin\python.exe -m unittest discover -s tests -k test_divide_by_zero_is_re
```

## 环境

| 项 | 值 |
| --- | --- |
| 系统 | Windows（win32 10.0.26200 x64） |
| g++ | 16.1.0（MSYS2 UCRT64，`C:\msys64\ucrt64\bin\g++.exe`） |
| Python | 3.14.6（`C:\msys64\ucrt64\bin\python.exe`） |
| 配置 | 仓库自带 `config.json`：`time_limit=1.0`，`compile_time_limit=60.0` |

## 汇总

34 个用例，**8 个失败**，全部对应下表；其余 26 个通过。

| 编号 | 严重程度 | 位置 | 现象 | 失败用例 |
| --- | --- | --- | --- | --- |
| B1 | 高 | `ojlib.py:244 run_program` | 崩溃（除零 / 栈溢出）被判成 TLE | `test_divide_by_zero_is_re`、`test_stack_overflow_is_re` |
| B2 | 高 | `ojlib.py:244 run_program` | 超时只杀直接子进程，进程树残留，并且多等 5 秒 | `test_tle_kills_the_whole_process_tree` |
| B3 | 高 | `ojlib.py:217 compile_cpp` | 编译超时不生效，`cc1plus` 继续编译 | `test_compile_timeout_stops_the_compiler_process_tree`、`test_compile_timeout_with_real_gpp_leaves_no_cc1plus` |
| B4 | 中 | `duipai.py:136` | 我的程序崩溃被报成「超时」（B1 的下游影响） | `test_duipai_reports_runtime_error_of_my_program` |
| B5 | 低 | `ojlib.py:153 normalize_input_bytes` | 只有 CR 换行的输入不归一化 | `test_cr_only_input_read_by_getline` |
| B6 | 低 | `ojlib.py:70 resolve_tool` | 找不到 python 时回退到 Microsoft Store 的别名 | `test_python_fallback_is_a_working_interpreter` |

---

## B1（高）崩溃被判成 TLE，而不是 RE

**位置**：`ojlib.py:244 run_program()`，`ojlib.py:258` 的 `proc.communicate(..., timeout=time_limit)`。

**复现步骤**

1. 写一个运行时除零的程序 `dz.cpp`：

   ```cpp
   #include <cstdio>
   int main() { volatile int a = 10, b = 0; printf("%d\n", a / b); return 0; }
   ```

2. `g++ -std=c++17 -O2 -Wall -o dz.exe dz.cpp`
3. 用默认时限评测：`python judge.py <题号> dz.cpp --tl 1.0`
   （或直接 `ojlib.run_program("dz.exe", b"", 1.0)`）

**实际行为**：判 `TLE`，该测例耗时 1.01s（正好把时限跑满），崩溃退出码丢失。
栈溢出（`__attribute__((noinline))` 深层递归 + `volatile char buf[2048]`）表现完全一样。

**期望行为**：判 `RE`，并带上崩溃退出码（除零 `0xC0000094` / 栈溢出 `0xC00000FD`）。

**定位线索（未改动代码）**

- 程序其实瞬间就崩了，但 Windows 的错误报告进程 `WerFault.exe` 会继承子进程的
  stdout/stderr 管道句柄，`communicate()` 一直等不到 EOF，于是撞上时限被当成超时。
- 对照用例 `test_divide_by_zero_is_re_with_long_time_limit`（时限 30s）能正确判 `RE`，
  说明只要时限比 WerFault 的耗时长，崩溃码就能拿到；默认 `time_limit=1.0` 必然复现。
- 验证根因时在父进程里临时设了 `SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX)`
  （子进程继承），同一程序立刻以 0.01s 返回并判 `RE`。**测试文件里故意没有设这个**，
  否则会把问题掩盖掉。

**影响**：默认时限下，任何崩溃的提交都会被记成「超时」，既拿不到退出码，
又要白白耗满一个时限；`duipai` 也跟着错（见 B4）。

---

## B2（高）超时只杀直接子进程，进程树残留，且多等 5 秒

**位置**：`ojlib.py:261 proc.kill()`，以及 `ojlib.py:263` 的 `proc.communicate(timeout=5)`。

**复现步骤**

1. 写一个会再拉起一个自己（同样死循环）的程序，用 `_spawnl(_P_NOWAIT, argv[0], argv[0], "child", 0)`；
   两个进程都把自己的 PID 写进 `OJ_EDGE_PIDFILE` 指定的文件。
2. `ojlib.run_program("spawn.exe", b"", 1.0)`。
3. 读出孙进程 PID，检查它是否还在。

**实际行为**

- 孙进程仍然存活（`test_tle_kills_the_whole_process_tree` 每次运行都复现，PID 每次不同），
  `proc.kill()` 只 Terminate 了直接子进程。
- 残留进程一直占着 stdout/stderr 管道，`run_program` 实际用了约 6s 才返回
  （1s 时限 + 二次 `communicate(timeout=5)` 超时），并且这条分支把 `out` / `err` 丢成空字节串。
- 二次 communicate 超时后 `Popen` 没被 wait，Python 会打印
  `ResourceWarning: subprocess N is still running`。

**期望行为**：超时后整棵进程树都被杀掉；`run_program` 在时限附近返回；
超时前已经产生的输出不要被清空。

**说明**：单个死循环程序（不拉子进程）是能被正常杀掉的，
`test_tle_kills_the_child_process` 通过；问题只出在进程树。

---

## B3（高）编译超时不生效，编译器子进程继续跑

**位置**：`ojlib.py:217 compile_cpp()`，`ojlib.py:228` 的 `subprocess.run(..., timeout=limit)`。

`subprocess.run` 超时后只 kill 驱动进程（g++），而 g++ 拉起的 `cc1plus` 会继承管道继续编译；
随后 `subprocess.run` 内部的 `communicate()` 会一直等到管道关闭才抛 `TimeoutExpired`。
结果是「超时」只是把结果推迟了，编译并没有被打断。

**复现步骤 A（确定性，用假编译器）**

1. 编译一个假 g++：先把自己的 PID 写文件，再 `_spawnl` 一个带 `cc1` 参数的自己，
   两个进程都 `Sleep(20000)`。
2. `mock.patch.object(ojlib, "resolve_tool", return_value=fake_gpp)`，
   把 `compile_time_limit` 设成 1.0，调用 `ojlib.compile_cpp(...)`。

**实际行为 A**：`compile_cpp` 返回 `ok=False`、文案是「编译超时（超过 1.0 秒）」，
但**实际用了 20.15s 才返回**（一直等到假 cc1 自己睡醒）。

**复现步骤 B（真实 g++）**

1. 生成一份 40 万条 `acc += n;` 语句的源文件（约 5.5MB），先量一次完整编译时间（约 1.9s）。
2. 把 `compile_time_limit` 设成 0.3 再编译同一份源文件，同时用 `tasklist` 轮询 `cc1plus.exe`。

**实际行为 B**：超时后 `cc1plus.exe` 仍被采样到在运行（0.62s / 0.90s / 1.25s / 1.52s / 1.82s），
超时调用实际耗时约 1.7s，接近完整编译时间——超时几乎没有打断编译。

**期望行为**：到点就停，`compile_cpp` 在时限附近返回，不留下 `cc1plus`，
调用方拿到的「编译超时」是真实发生的。

**影响**：机试场景里一份写错的大模板可能让后台编译器一直吃 CPU，
前端要等编译真正结束才拿到结果（页面会一直停在「评测中」）。

---

## B4（中）duipai 把崩溃报成「我的程序超时」

**位置**：`duipai.py:136`（`my_run["status"] == "TLE"` 分支）。

**复现步骤**

1. 「我的程序」用上面 B1 的除零程序，「暴力程序」用正常回显程序，生成器打印 `1 2` / `3 4`。
2. `python duipai.py my.cpp brute.cpp gen.py 1 --tl 1.0`

**实际行为**：退出码 1，但 `duipai_out/fail_*/info.json` 里
`"reason": "我的程序超时（超过 1.0s）"`，`my_returncode` 也不是崩溃码。

**期望行为**：`reason` 应为「我的程序运行错误（退出码 …）」。

**说明**：这是 B1 的下游表现——`run_program` 把崩溃判成了 TLE。
修 B1 时这条会跟着好；`duipai.py:138` 本身的判断逻辑没问题。

---

## B5（低）只有 CR 换行的输入不做归一化

**位置**：`ojlib.py:153 normalize_input_bytes()`，只做了 `data.replace(b"\r\n", b"\n")`。

**复现步骤**

1. 测例输入文件写成 `abc\rdef\r`（老式 CR 换行）。
2. 被测程序用 `std::getline` 按行读并回显。

**实际行为**：整份输入被当成一行，程序输出 `[abc\rdef\r]`，判 `WA`
（`expected='[abc]'`，`actual='[abc'`，原因「输出行数不符」）。

**期望行为**：与 CRLF 一样归一化成 LF 后再喂给程序；或者在 README 里明确只支持 LF / CRLF。

**说明**：用 `scanf` / `cin >>` 读 token 的程序不受影响（`\r` 会被当空白跳过），
只有按行读的程序会中招。README 目前只承诺处理 CRLF，所以定为低严重度。

---

## B6（低）找不到 python 时回退到 Microsoft Store 的别名

**位置**：`ojlib.py:70 resolve_tool()`。

**复现步骤**

1. 构造一份没有 `python` 键的配置（模拟 `config.json` 被删掉该项或路径写错）。
2. `ojlib.resolve_tool(cfg, "python")`，再对返回的路径跑 `--version`。

**实际行为**：返回 `C:\Users\<用户>\AppData\Local\Microsoft\WindowsApps\python.EXE`，
执行 `--version` 退出码 9009，输出
`Python was not found; run without arguments to install from the Microsoft Store...`。
`resolve_tool` 只用 `shutil.which` 判断「文件存在」，没有验证它真的能用，
于是 `duipai` 的数据生成器会以「数据生成器运行失败」这种含糊信息挂掉。

**期望行为**：回退到的工具应当是能真正运行的解释器（例如优先 `sys.executable`，
或对候选路径做一次 `--version` 校验）。

---

## 已验证没有问题的部分（26 个通过用例）

- **超时杀进程**：单个死循环程序超时后确实被杀（`test_tle_kills_the_child_process`）。
- **大输出不卡死**：10MB stdout、10MB stderr 都能完整收回（10 504 000 字节）；
  10MB 输出后再死循环也能返回且不丢输出；程序不读 stdin 时喂 10MB 输入也不卡。
- **崩溃判定**：时限足够长（30s）时，除零与栈溢出都能正确判 `RE` 并保留退出码。
- **输入/输出比对**：CRLF 输入、行尾空格/制表符、输入末尾多出空行、输入末尾没有换行、
  期望输出末尾多出空行、程序输出 CRLF 而期望是 LF —— 全部判 `AC`；
  期望行首空格、中间空行 —— 正确判 `WA`（与 README 规则一致）。
- **中文 + 空格路径**：编译、运行、`judge`、`duipai` 全流程都正常；
  题号带中文会被 `problem_dir` 拒绝（符合现有规则）。
- **duipai**：发现第一组不一致就停下并保存 `input.txt` / `my.out` / `brute.out` /
  `my.stderr` / `brute.stderr` / `info.json`；全部一致时返回 0 且不留反例目录。
- **找不到可执行文件**：`run_program` 返回 `status="ERROR"`。

## 运行时的副作用

跑崩溃类用例（B1、B4）时 Windows 会拉起 `WerFault.exe` 崩溃报告进程，可能弹窗。
测试在每个用例结束时只清理「本次运行期间新出现」的 `WerFault.exe`，
并会杀掉用例里记录到的残留 PID（孙进程、假编译器），不会动机器上原有的进程。
