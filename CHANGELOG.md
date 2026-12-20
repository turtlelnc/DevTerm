# 变更记录

## v0.12.1(build 261220)

- 修复智能体等待回复时因读取超时退出的问题。输入光标跟随侧边栏草稿，忙碌时再次发送会保留草稿。
- 在头文件指令中自动配对尖括号，支持退格成对删除和跳过已有的右尖括号。
- 修复 Node.js 版在括号平衡的普通行后继续增加缩进的问题。
- 修复 Windows 编辑区中文注释的占位问题，以及 Node.js 版分段接收 UTF-8 和横向滚动时的中文显示问题。

## v0.12.0(build 261213)

### 修复

- 编辑区右侧新增垂直滚动条，底部新增水平滚动条。拖动滑块、点击轨道翻页、滚轮在轨道上滚动都可用；内容能完整显示时对应滚动条自动隐藏。
- 复制粘贴重写。Ctrl+V 直接读取系统剪贴板并一次插入整段文本，Ctrl+C 复制选区或当前行；Windows 通过 Win32 剪贴板 API 读取，macOS 走 pbcopy，Linux 依次尝试 wl-copy、xclip、xsel，最后回退到 OSC 52。没有括号粘贴模式的终端里，连续输入会按一段文本处理，粘贴不再逐字符重排。
- 动态选区。拖动鼠标时选区实时更新，指针越过文字区上下边界会自动滚动；新增双击选中标识符、三击选中整行、Shift 加单击扩展选区。
- Windows 鼠标事件带上修饰键与双击标记，窗口尺寸变化时不再丢失滚轮事件。

### 新增

- 命令面板：Ctrl+Shift+P 或 F7 打开，列出 new、open、save、build、run、settings、reading、chat、agent、标签页、复制粘贴与退出，每行显示原有快捷键。
- 智能体侧边栏：chat 命令或 Ctrl+Shift+C 打开，右侧显示与 codex.cpp 的对话记录和输入行，输出实时追加，编辑器保持可用。
- 智能体窗口：agent 命令把终端交给 codex.cpp，退出后返回编辑器。
- 发布包内置 codex.cpp。scripts/package.py 按平台下载对应副本，用发布页的 SHA-256 校验后打进单文件；运行时依次查找 DEVTERM_CODEX、内置副本、PATH。
- 阅读模式：reading 命令、--reading 参数或 devterm reading 启动，左侧文件树、右侧预览，Markdown 渲染标题、列表、引用、表格、代码块与链接。
- Node.js 版：源码在 src-node/，通过 @turtlelnc/devterm 安装后用 devterm 命令启动，与 Python 版共用同一套界面规则，自带 node:test 测试与 --selftest。
- CLI 新增 --version、--reading、--chat、--agent，以及 reading、chat、agent、palette 四个命令词。

### 变更

- 编辑区高度让出一行给水平滚动条，状态栏与提示栏位置相应调整。
- 提示栏改为显示 Ctrl+V 粘贴、F7 命令面板与 F8 补全。
- 复制实现统一到 clipboard 模块，复制失败时回退到终端剪贴板。
