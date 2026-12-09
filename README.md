# DevTerm

DevTerm 是一个在终端里编辑、编译和运行 C/C++ 的编辑器。它支持语法高亮、行号、自动缩进和多文件项目。Release 中每个平台各有一个可执行文件，内置 Zig 0.15.2 的 C/C++ 编译器与运行库。首次编译会将工具链解包到当前用户的缓存目录。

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

## GNU GCC/G++ 版

在 Release 中选择带 devterm-gcc- 前缀的文件。这个预编译版使用系统安装的 GNU GCC/G++，包括 GNU 的 C++ 标准库和运行时。它适合需要复现 GCC 行为、匹配评测机或使用 GCC 专有选项的场景。默认发行包仍提供内置 Zig。

- macOS 可以用 Homebrew 安装 GCC（brew install gcc）。DevTerm 会识别带版本号的 GNU gcc 和 g++，并跳过 Apple Clang。
- Windows 可以使用 MSYS2 UCRT64 的 mingw-w64-ucrt-x86_64-gcc，在 UCRT64 环境启动或将 ucrt64/bin 加入 PATH。
- Linux 安装发行版提供的 gcc 和 g++。

可以分别用 DEVTERM_GCC 和 DEVTERM_GXX 指定 GNU 编译器路径。构建日志会显示实际使用的编译器。打包脚本使用 --toolchain gcc 构建这一版。

## 快捷键

| 操作 | macOS（配置终端映射后） | 通用键位 |
| --- | --- | --- |
| 编译 | ⌘B | Ctrl+B 或 F9 |
| 编译并运行 | ⌘R | Ctrl+R 或 F5 |
| 保存 | ⌘S | Ctrl+S |
| 编译设置 | ⌘, | F6 |
| 补全标识符 | | Ctrl+Space 或 F8 |
| 新建文件 | ⌘N | F4 |
| 打开文件 | ⌘O | Ctrl+O |
| 手动输入路径或新建文件 | | F2 |
| 全选当前文件 | ⌘A | Ctrl+A |
| 复制选区或当前行 | ⌘C | Ctrl+C |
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

DevTerm 会扫描当前文件所导入的头文件及其依赖，为识别到的类型、函数和宏着色。内置类型、命名空间、字面量和头文件路径也有独立的样式。添加或移除 #include 后会更新高亮。声明优先通过 Tree-sitter 语法树识别，语法树恢复失败的区域由轻量扫描补充。复杂模板和同名符号的颜色仍可能有偏差。

## 编辑器设置

在支持鼠标报告的终端里，单击代码即可移动光标，按住鼠标左键拖动可以选中文字，再按 Ctrl+C 复制。Windows 终端如果拦截了鼠标，请取消终端自己的选区后再拖动。按 ⌘, 或 F6，再选 3 Editor，按数字修改行号、自动补全、括号配对、自动缩进、缩进宽度、Tab 转空格、语法颜色和鼠标点选。设置会自动保存，Esc 返回编辑区。

## 多文件编辑与构建

不带路径启动时会打开空白的未命名 C++ 标签页。按 ⌘N 或 F4 可以再开一个。首次保存时，macOS 会打开系统存储对话框，其他平台会提示输入保存路径。

按 ⌘O 或 Ctrl+O 打开文件，macOS 会打开系统文件选择框，其他平台会提示输入文件路径。打开的文件会加入顶部的标签栏。手动输入的路径不存在时，DevTerm 会先询问是否创建。Ctrl+N 和 Ctrl+P 切换文件，每个标签页保留自己的光标和未保存改动。⌘F 或 Ctrl+F 搜索当前文件，F3 跳到下一个匹配。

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

打包要在目标平台原生运行。脚本校验官方 Zig 压缩包的 SHA-256 后再把它打进可执行文件。GitHub Actions 为五个目标打包并运行单文件与混合语言项目测试。推送 `v*` 标签后，只有五个目标全部通过才会创建 Release 并附上可执行文件和校验和。Zig 发行包的许可证和各运行库声明随工具链保留。
