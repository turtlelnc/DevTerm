# DevTerm

DevTerm 是一个在终端里编辑、编译和运行 C/C++ 的编辑器。它支持语法高亮、行号、自动缩进和多文件项目。Release 中每个平台各有一个可执行文件，内置 Zig 0.15.2 的 C/C++ 编译器与运行库。首次编译会将工具链解包到当前用户的缓存目录。

v0.12.0 增加了命令面板、智能体侧边栏、阅读模式，以及一份用 Node.js 实现的同款版本。Release 的单文件里同时打包了 codex.cpp 智能体。

## 运行

在 GitHub Releases 中选择 Linux x86-64、Linux ARM64、macOS Intel、macOS Apple Silicon 或 Windows x64 文件。安装包构建通过后，Release 会附上 `SHA256SUMS`。

Linux 示例：

```sh
chmod +x devterm-x86_64-linux
./devterm-x86_64-linux main.cpp
```

在 macOS 上，把文件名替换为 `devterm-aarch64-macos` 或 `devterm-x86_64-macos`。当前 CI 使用 PyInstaller 提供的临时签名，没有 Apple Developer ID 公证。macOS 可能要求在「系统设置 → 隐私与安全性」中确认打开。Windows 使用 Windows Terminal 或 PowerShell 运行 `.\devterm-x86_64-windows.exe main.cpp`。

从源码运行需要 Python 3.12 和 PATH 中的 GCC/G++。安装 requirements-release.txt 中的依赖可启用 Tree-sitter 语法树分析，发布包已内置这些依赖。Windows 还需要 `windows-curses`。

```sh
python3 devterm.py main.cpp
python3 devterm.py --build devterm.json
python3 devterm.py --run devterm.json
```

源码运行可使用系统 GNU GCC/G++，并用 DEVTERM_GCC 和 DEVTERM_GXX 指定路径。官方单文件发布包内置 Zig。

Node.js 版可以直接在终端启动，不需要 Python、curses 或任何原生模块：

```sh
npm install -g @turtlelnc/devterm
devterm main.cpp
devterm reading .
```

源码在 src-node/，细节见 [src-node/README.md](src-node/README.md)。

DevTerm 也接受把界面直接作为命令启动：`devterm reading [路径]`、`devterm chat [文件]`、`devterm agent`、`devterm palette`，分别对应阅读模式、智能体侧边栏、codex.cpp 窗口和命令面板。

## 快捷键

| 操作 | macOS（配置终端映射后） | 通用键位 |
| --- | --- | --- |
| 编译 | ⌘B | Ctrl+B 或 F9 |
| 命令面板 | | Ctrl+Shift+P 或 F7 |
| 编译并运行 | ⌘R | Ctrl+R 或 F5 |
| 保存 | ⌘S | Ctrl+S |
| 编译设置 | ⌘, | F6 |
| 补全标识符 | | Ctrl+Space 或 F8 |
| 新建文件 | ⌘N | F4 |
| 打开文件 | ⌘O | Ctrl+O |
| 手动输入路径或新建文件 | | F2 |
| 全选当前文件 | ⌘A | Ctrl+A |
| 复制选区或当前行 | ⌘C | Ctrl+C |
| 粘贴剪贴板 | ⌘V | Ctrl+V |
| 智能体侧边栏 | | Ctrl+Shift+C |
| 搜索当前文件 | ⌘F | Ctrl+F |
| 查找下一个匹配 | | F3 |
| 下一个或上一个标签页 | | Ctrl+N / Ctrl+P |
| 向左或向右扩选 | | Shift+← / Shift+→ |
| 跳到行首或行尾 | ⌘← / ⌘→ | Home / End |
| 选到行首或行尾 | ⌘Shift+← / ⌘Shift+→ | Shift+Home / Shift+End |
| 退出 | | Ctrl+Q |

DevTerm 启动时会检测终端的扩展键盘协议，在支持的终端中自动识别传入的 Command 组合键。底部快捷键栏会显示当前模式。终端拦截的组合键需要在终端设置里映射。在 iTerm2 的 **Settings → Profiles → Keys → Key Mappings** 为 DevTerm 使用的配置添加以下映射。每项选择 **Send Hex Code**，输入对应的字节。

| 按键 | 字节 |
| --- | --- |
| ⌘B | `0x1b 0x62` |
| ⌘R | `0x1b 0x72` |
| ⌘S | `0x1b 0x73` |
| ⌘O | `0x1b 0x6f` |
| ⌘N | `0x1b 0x6e` |
| ⌘A | `0x1b 0x61` |
| ⌘C | `0x1b 0x63` |
| ⌘F | `0x1b 0x66` |
| ⌘, | `0x1b 0x2c` |
| ⌘← | `0x1b 0x5b 0x48` |
| ⌘→ | `0x1b 0x5b 0x46` |
| ⌘Shift+← | `0x1b 0x5b 0x31 0x3b 0x32 0x48` |
| ⌘Shift+→ | `0x1b 0x5b 0x31 0x3b 0x32 0x46` |

左向行首快捷键先跳到缩进后第一个非空白字符前，再按一次跳到行的最左端。选到行首的快捷键使用同样的规则。复制会保留选区。没有选区时会复制当前整行，并带上该行已有的换行符。macOS 和 Windows 使用系统剪贴板，其他平台需要终端支持 OSC 52。输入、粘贴或删除会替换或移除选中的文字。单独按 Esc 可清除选区。

如果逗号组合键被全局设置占用，可使用 F6。终端配置也可以先将自己的同名绑定改到其他组合键，再使用上表的应用绑定。

在 C/C++ 源文件和头文件中，输入 `(`、`[`、`{` 或引号会补上配对符号。输入右侧符号时，光标会跳过已有的配对符号。在 `{}` 中按 Enter 会展开代码块并缩进一层。输入常见的具名 struct、class、union 或 enum 定义时，左大括号会配对补上右大括号和分号。输入时光标旁会显示 C/C++ 关键字、当前文件中识别到的函数和变量，以及已导入头文件中识别到的声明。头文件名来自当前目录和编译器的实际搜索路径。候选排序会参考光标附近的声明、已导入头文件以及本次编辑中选过的候选。用 ↑ / ↓ 切换、Tab 或 Enter 确认，Esc 暂时关闭，继续输入后会重新显示。Ctrl+Space 或 F8 也可以手动打开候选菜单。支持括号粘贴模式的终端会保留粘贴文本里的换行和缩进。

## 语法高亮

DevTerm 会扫描当前文件所导入的头文件及其依赖，为识别到的类型、函数和宏着色。内置类型、命名空间、字面量和头文件路径也有独立的样式。()、[] 和 {} 按嵌套层级循环使用不同颜色，光标旁的配对括号会额外高亮。滚动到代码块内部时，已经滚出视野的作用域起始行会按从外到内的顺序固定在顶部，保留原始行号、缩进和整行内容。添加或移除 #include 后会更新高亮。头文件和较大源码的符号索引在后台更新，扫描时仍可继续编辑。声明优先通过 Tree-sitter 语法树识别，语法树恢复失败的区域由轻量扫描补充。复杂模板和同名符号的颜色仍可能有偏差。

## 编辑器设置

在支持鼠标报告的终端里，滚轮每格上下移动一行，Shift 加滚轮向左右移动。Page Up / Page Down 跳转一页。文末允许再滚动约半屏，键盘移动光标时尽量保留上下文。单击代码即可移动光标，按住鼠标左键拖动可以选中文字，再按 Ctrl+C 复制。Windows 终端如果拦截了鼠标，请取消终端自己的选区后再拖动。按 ⌘, 或 F6，用方向键或鼠标修改行号、自动补全、括号配对、自动缩进、缩进宽度、Tab 转空格、语法颜色和鼠标点选。设置会自动保存，Esc 返回编辑区。

## 滚动条与选区

编辑区右侧是垂直滚动条，底部是水平滚动条。拖动滑块移动视口，点击轨道翻动一页，滚轮在轨道上同样有效；内容能完整显示时对应的滚动条自动隐藏。按住鼠标左键拖动会实时更新选区，指针越过文字区上下边界时会自动滚动；双击选中标识符，三击选中整行，Shift 加单击扩展选区。复制与粘贴走系统剪贴板，粘贴的整段文本一次插入，不会逐字符重排。

## 命令面板

按 Ctrl+Shift+P 或 F7 打开命令面板，输入命令名筛选：new、open、open path、save、save as、build、run、settings、find、reading、chat、agent、next tab、previous tab、close tab、copy、paste、select all、quit。每行右侧显示该命令原有的快捷键，回车执行，Esc 关闭。原来的快捷键全部保留，命令面板只是把它们列出来。

## 智能体侧边栏

按 Ctrl+Shift+C 或在命令面板执行 chat，编辑区右侧打开侧边栏：上方是对话记录，下方是输入行。回车把任务交给 codex.cpp，输出实时追加，编辑器在这期间仍可继续编辑；Esc 取消本轮，Ctrl+Shift+C 关闭侧边栏。在命令面板执行 agent 则会把终端整个交给 codex.cpp 的界面，退出后回到编辑器。

codex.cpp 的查找顺序是：环境变量 `DEVTERM_CODEX`、发布包内置的副本、PATH 中的 `codex-cpp`。发布包内置副本由 `scripts/package.py` 下载并按 codex.cpp 发布页的 SHA-256 校验后一起打包。三者都找不到时，侧边栏会直接说明该设置哪个变量。模型登录与工作区权限由 codex.cpp 自己管理，DevTerm 只负责启动与显示。

## 阅读模式

在命令面板执行 reading，或用 `devterm reading [路径]` 启动。左侧是当前目录的文件树，回车展开或预览，← 收起，Tab 在文件树与预览之间切换焦点；右侧是预览：Markdown 渲染标题、列表、引用、表格、代码块与链接，代码和文本按行显示，超过 1 MiB 或二进制的文件给出说明。Ctrl+O 可以打开任意路径，Esc 回到编辑器。

## 多文件编辑与构建

不带路径启动时会打开空白的未命名 C++ 标签页。按 ⌘N 或 F4 可以再开一个。首次保存时，macOS、Windows 和支持图形对话框的 Linux 桌面会打开存储对话框。

按 ⌘O 或 Ctrl+O 打开文件，macOS 和 Windows 使用系统文件对话框，Linux 桌面通过 Zenity 或 KDialog 打开图形对话框。没有可用的桌面对话框时，会提示输入文件路径。打开的文件会加入顶部的标签栏。手动输入的路径不存在时，DevTerm 会先询问是否创建。Ctrl+N 和 Ctrl+P 切换文件，每个标签页保留自己的光标和未保存改动。⌘F 或 Ctrl+F 搜索当前文件，F3 跳到下一个匹配。

编辑器里的编译和运行只使用当前标签页的 C/C++ 文件。按 ⌘, 或 F6 可以设置当前文件的额外编译参数或链接参数。用 Ctrl+U 清空参数栏，Enter 保存。设置保存在当前文件目录的 .devterm 中，例如 main.cpp 对应 .devterm/main.cpp.json。

在命令行运行 `devterm --build devterm.json` 或 `devterm --run devterm.json` 可以构建多文件项目。示例配置如下。

```json
{
  "name": "hello",
  "sources": ["src/main.cpp", "src/helper.c"],
  "c_flags": ["-std=c17", "-Wall", "-Wextra", "-g", "-Iinclude"],
  "cpp_flags": ["-std=c++17", "-Wall", "-Wextra", "-g", "-Iinclude"],
  "link_flags": []
}
```

每个源文件按其语言编译。项目包含 C++ 时会用 C++ 驱动链接，跨语言函数的声明需使用 `extern "C"`。路径和编译器选项都相对于项目目录，编译器输出直接显示在终端，编译成功后可执行文件位于 `.devterm/build/`。没有项目配置时会编译当前源文件。

## 打包与发布

```sh
python3 -m pip install -r requirements-release.txt
python3 scripts/package.py
python3 tests/smoke_build.py ./dist/devterm-x86_64-linux
```

打包要在目标平台原生运行。脚本校验官方 Zig 压缩包的 SHA-256 后再把它打进可执行文件。`scripts/package.py` 会把 codex.cpp 对应平台的副本一起打进单文件（用 `--codex never` 跳过嵌入）。GitHub Actions 为五个目标打包并运行单文件、混合语言项目、终端交互与新版界面测试，并在推送标签时运行 Node.js 版测试；仓库配置了 `NPM_TOKEN` 时同时发布 `@turtlelnc/devterm`。推送 `v*` 标签后，只有五个目标全部通过才会创建 Release 并附上可执行文件和校验和。Zig 发行包的许可证和各运行库声明随工具链保留。
