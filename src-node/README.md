# DevTerm（Node 版）

DevTerm 是一个在终端里编辑、编译和运行 C/C++ 的编辑器。这个 Node.js 版本与 Python 版共用同一套界面：顶部是标签栏，中间是代码区，右侧是滚动条，底部依次是横向滚动条、状态行和快捷键栏。它不需要编译，没有 npm 依赖，Node 18 以上即可运行，在 Windows Terminal、macOS 和 Linux 终端里表现一致。

## 安装与运行

从源码运行时只需要 Node 18 或更高版本，以及 PATH 中的 GNU GCC/G++（也可以用 DEVTERM_GCC 和 DEVTERM_GXX 指定路径；装了 Zig 时会退回到 `zig cc` / `zig c++`）。

```sh
node bin/devterm.js main.cpp
node bin/devterm.js --build main.cpp
node bin/devterm.js --run main.cpp
```

用 npm 安装后可以直接使用 `devterm` 命令：

```sh
npm install -g @turtlelnc/devterm
devterm main.cpp
```

不带参数启动时会打开一个空白的未命名 C++ 标签页。

## 命令行

| 参数 | 说明 |
| --- | --- |
| `devterm [file]` | 打开文件进入编辑器 |
| `--build FILE` | 编译文件或 `devterm.json` 项目后退出 |
| `--run FILE` | 编译并运行后退出 |
| `--reading PATH` | 直接在阅读模式中打开路径 |
| `--selftest` | 不进入全屏界面，跑一遍内置自检 |
| `--no-mouse` | 完全不启用鼠标上报 |
| `--no-colour` | 只用属性（加粗、反显、变暗）表达，不使用颜色 |
| `--help` / `--version` | 显示帮助或版本 |

未知参数会以退出码 2 结束，并打印一行用法。

## 快捷键

| 操作 | 按键 |
| --- | --- |
| 打开文件 | Ctrl+O |
| 手动输入路径 | F2 |
| 新建文件 | F4 |
| 保存 | Ctrl+S |
| 另存为 | 命令面板 → Save as… |
| 编译 | Ctrl+B 或 F9 |
| 编译并运行 | Ctrl+R 或 F5 |
| 查找 / 查找下一个 | Ctrl+F / F3 |
| 下一个 / 上一个标签页 | Ctrl+N / Ctrl+P |
| 关闭标签页 | Ctrl+W |
| 全选、复制、剪切、粘贴 | Ctrl+A、Ctrl+C、Ctrl+X、Ctrl+V |
| 撤销 / 重做 | Ctrl+Z / Ctrl+Y |
| 命令面板 | Ctrl+K、Ctrl+Shift+P 或 F7 |
| 编辑器设置 | F6 |
| 阅读模式 | F8 |
| 侧边栏 agent | Ctrl+Shift+C |
| 退出 | Ctrl+Q |

选中文字后按 Ctrl+C 复制选区，没有选区时复制整行。Ctrl+V 把系统剪贴板的内容一次性插入，不会逐字重绘；剪贴板不可用时状态行会说明，可以改用终端自己的粘贴快捷键（bracketed paste 会当成一次编辑处理）。粘贴内容里的 NUL 和其他控制字符会被丢掉，制表符和换行保留，CRLF 统一为 LF。

鼠标可以在两个方向上拖动滚动条、点击轨道翻页、滚轮滚动；双击选词，三击选整行，Shift 点击扩选，按住拖动时指针移出代码区会自动滚动。所有这些操作都有对应的键盘等价方式，`--no-mouse` 会彻底关闭鼠标上报。

## 命令面板

按 Ctrl+K（或 Ctrl+Shift+P、F7）打开命令面板：`> ` 输入行下面最多列出 10 条命令，每行右侧对齐显示快捷键。输入会做模糊匹配，`open`、`save`、`build`、`run`、`settings`、`new`、`reading`、`chat`、`agent` 都能直接命中对应命令。上下方向键和 Page Up / Page Down 选择，Enter 执行，Esc 关闭。

## 阅读模式

`reading` 命令或 F8 进入阅读模式：左列 28 格是当前目录的文件树，文件夹排在文件前面，按名称不区分大小写排序，中间是一格分隔线，右侧预览选中的文件。Markdown 会渲染标题、列表、代码块、表格和链接；C/C++ 和普通文本带行号和语法着色；超过 1 MiB 的文件和二进制文件只显示一条提示。上下移动、右展开、左收起、Enter 打开，Ctrl+O 可以直接输入任意路径，Esc 回到编辑器。

## 侧边栏 agent

`chat` 命令或 Ctrl+Shift+C 在右侧打开 40% 宽（最少 30 格）的 agent 侧边栏。输入提示词按 Enter 后，DevTerm 会以当前文件所在目录为根运行 codex-cpp，输出逐行流进对话区，运行期间显示 `Codex is working`，编辑器仍然可以继续操作。Esc 取消正在进行的输出，Ctrl+Shift+C 关闭侧边栏。

查找 codex-cpp 的顺序是：环境变量 DEVTERM_CODEX，其次是与 node 可执行文件同目录的 codex-cpp，最后是 PATH。找不到时对话区会提示：`codex-cpp was not found. Set DEVTERM_CODEX or install it, then run chat again.`

`agent` 命令会离开全屏界面，直接运行 codex-cpp 自己的界面，结束后回到编辑器。

## 编译与运行

编译和运行只针对当前标签页的 C/C++ 文件。DevTerm 会先保存未保存的改动，然后离开全屏界面执行编译器，输出直接显示在终端里，最后停在 `Press Enter to return to the editor.`；按 Enter 回到编辑器，失败原因保留在状态行且以 `Error: ` 开头。

Ctrl+O 打开文件之外，额外编译参数和链接参数在 F6 设置里填写，按当前文件的相对路径保存在 `.devterm/<文件名>.json` 中，例如 `main.cpp` 对应 `.devterm/main.cpp.json`。

多文件项目用 `devterm.json`：

```json
{
  "name": "hello",
  "sources": ["src/main.cpp", "src/helper.c"],
  "c_flags": ["-std=c17", "-Wall", "-Wextra", "-g", "-Iinclude"],
  "cpp_flags": ["-std=c++17", "-Wall", "-Wextra", "-g", "-Iinclude"],
  "link_flags": []
}
```

每个源文件按扩展名选择 C 或 C++ 编译器，项目中有 C++ 时用 C++ 驱动链接，可执行文件放在 `.devterm/build/` 下。

## 编辑器设置

F6 打开设置列表，方向键或 Tab 移动，Enter 或点击切换：行号、输入补全、括号配对、自动缩进、缩进宽度、Tab 转空格、语法颜色和鼠标点选。设置保存在用户配置目录（Windows 为 `%APPDATA%\devterm\editor.json`，macOS 为 `~/Library/Application Support/devterm/editor.json`，其他平台为 `$XDG_CONFIG_HOME` 或 `~/.config/devterm/editor.json`），与 Python 版共用同一份文件。

## 界面约定

界面从不绘制背景色，颜色只用于前景和属性，所以用户自己的终端主题一直有效。同一屏只有一个强调色：滚动条滑块或获得焦点的窗格标题二者取其一。分栏之间用一列空白隔开，阅读模式和侧边栏的分隔线是一列变暗的竖线，获得焦点时才变成反显加粗。错误信息在状态行以红色并带 `Error: ` 前缀显示，不依赖颜色单独传达含义。

## 已知限制

- 没有图形文件对话框：Ctrl+O 和 F2 都是输入路径，路径不存在时状态行会提示。
- 没有补全弹窗：Python 版依赖 Tree-sitter 的符号索引，这里只保留关键字与括号、类型定义的着色。
- 没有固定作用域标题行（sticky scopes）。
- Ctrl+V 需要系统剪贴板工具：Windows 用 PowerShell（`Get-Clipboard` / `Set-Clipboard`），macOS 用 pbcopy/pbpaste，Linux 用 wl-clipboard 或 xclip，都不可用时退回 OSC 52，再不行只提示改用终端粘贴。
- codex-cpp 需要自行安装或用 DEVTERM_CODEX 指定；没有它时侧边栏只显示提示，编辑器其余功能不受影响。
- 只使用系统编译器，不内置工具链；没有 GNU GCC/G++ 也没有 Zig 时编译会失败并提示设置 DEVTERM_GCC/DEVTERM_GXX。

## 自检与测试

```sh
node bin/devterm.js --selftest
node --test src-node/test
```

`--selftest` 不需要终端，会检查文本缓冲与撤销、命令面板排序、Markdown 渲染、两个方向的滚动条几何、按键解码、屏幕差分和 agent 参数构造，最后打印 `SELFTEST OK`。
