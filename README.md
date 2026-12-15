# 悬浮便签 · 桌面日程

一个面向 Windows 的本地桌面待办应用：贴在桌面上使用，任务与图片保存在本机；可选接入本地 Agent API 和只读 WeFlow MCP，从微信群消息中提取待办并在写入前人工核对。

![悬浮便签图标](桌面日程.jpg)

## 适合谁

- 想要常驻桌面的轻量日程，而不是浏览器或云端账户。
- 希望让本地 Agent 按受控 API 写入待办。
- 已自行部署 WeFlow，且希望从有权访问的微信群聊中**只读**提取日程。

## 下载安装（推荐）

1. 在本仓库的 [Releases](../../releases) 下载最新版 Windows 压缩包。
2. 解压到一个固定的英文字母路径（例如 `C:\Apps\DesktopTodo`），不要只移动其中的 EXE。当前便携 Python 在含中文/特殊字符的安装路径下可能无法加载标准扩展库。
3. 双击 `DesktopTodo.exe` 或 `StartDesktopTodo.bat`。
4. 首次启动会在同目录建立 `data/`，用来保存任务、图片、窗口状态和本机 API Token。

发行包自带 Python 运行环境和 Qt 依赖；日常使用不需要安装 Python、Node.js 或配置 PATH。任务数据从不随发行包或源码仓库发布。

## 核心功能

- 常驻桌面、可拖动和缩放；Windows “显示桌面”后仍保持可见。
- 隐藏到系统托盘后保持运行，点击托盘图标即可恢复；托盘暂不可用时自动回退到任务栏，不会留下找不到的隐藏进程。
- 四象限优先级：红（重要且紧急）、橙（重要不紧急）、蓝（紧急不重要）、白（不重要不紧急）。
- 日期、时段、重复规则、图片附件、搜索和已完成任务折叠。
- 已完成任务可逐条删除或一键“清空已完成”，误删可用 `Ctrl+Z` 撤销；悬停、按压、完成切换和提示都有轻量动效反馈。
- 本地 HTTP Agent API：Bearer Token、仅监听 `127.0.0.1`、批量幂等写入。
- 内置微信群扫描：先只读预览，再由你确认写入；不会发送消息或修改微信内容。
- 支持 `wechat-cli` 或 WeFlow MCP 作为消息来源；MCP 读取 `get_status`、`find_chats`、`read_messages` 三个只读工具。

## 日常使用

- 输入标题后按 Enter：快速新增今天的任务；点击标题打开详情。
- 勾选复选框完成任务。已完成任务会收在列表末尾的“已完成”分组，可折叠且状态会保存。
- 鼠标移到任务行时，行末会平滑显示 `×` 删除按钮（已完成行默认保留轻量 `×` 入口）；在“已完成”分组右侧点击“清空已完成”可一次删除当前列表中的已完成任务。两种删除都会立即生效，并可通过 `Ctrl+Z`（输入框内优先撤销输入）或菜单撤销。
- 右上角菜单可设置背景透明度、每日便签、开机启动、Agent Token、微信群扫描，以及“打开数据目录”。
- `Ctrl+N` 新建，`Ctrl+F` 搜索，详情窗口 `Ctrl+Enter` 保存，`Ctrl+Q` 完全退出。窗口关闭按钮只会隐藏到托盘；需要完全退出时请使用菜单或托盘菜单中的“退出”。

时间为本机本地时间；日期格式是 `YYYY-MM-DD`，时段格式是 `HH:MM`。若没有开始时间，应用不会保存单独的结束时间，而是保留为无时段任务。

## 给 Agent 的五分钟接入

启动应用后，在 `··· → Agent 接口与密钥` 复制 Token。API 只接受本机 `127.0.0.1:18765` 请求；完整协议见 [API.md](API.md)，可直接使用标准库客户端 [agent_client.py](agent_client.py)。

```python
from agent_client import upsert_tasks

upsert_tasks([{
    "source": "agent",
    "external_id": "calendar:meeting-2026-11-19",
    "title": "准备项目例会材料",
    "priority": "important_not_urgent",
    "date": "2026-11-19",
    "description": "由本地 Agent 写入；external_id 用于幂等更新。"
}])
```

Agent 的配置原则、curl 示例、幂等策略和敏感信息边界见 [AGENT_SETUP.md](AGENT_SETUP.md)。不要把 `data/config.json`、数据库、API Token 或聊天记录交给外部服务。

## 可选：WeFlow 微信 MCP

此功能只适用于你有权访问的本机聊天记录。请先依照 [Wechat_mcp](https://github.com/chuali-zi/Wechat_mcp) 的说明安装并检查 WeFlow；其当前项目需要 Node.js 22+、Python 环境和本机微信数据/密钥，并可运行 `weflow-mcp.cmd --ensure` 做准备检查。

然后复制 [examples/weflow-mcp.example.json](examples/weflow-mcp.example.json) 到你的 MCP 客户端配置中，替换所有示例路径。桌面应用的「微信群扫描 → AI 与连接」选择 `weflow MCP`，并指定包含 `mcpServers.weflow` 的配置文件。

配置必须直接使用 `node.exe` 启动 `build\\mcp\\server.cjs`，而不是 `.cmd`：应用刻意拒绝批处理文件，以保证子进程参数不经 Shell 解释。消息原文只在当前窗口中保留；只有点击“写入勾选日程”才会保存待办。

## 从源码运行和打包

开发环境：Windows 10/11、Python 3.12+；打包还需要 Windows 自带的 .NET Framework C# 编译器。界面依赖在 `requirements.txt`。

```powershell
python -m pip install -r requirements.txt
python app.py

# 运行所有单元测试
python -X utf8 -m unittest discover -s tests

# 生成可携带发行包（使用系统 Python；不会改写当前运行中的应用目录）
.\tools\package_release.ps1 -Version v0.1.0 -PythonPath (Get-Command python.exe).Source
```

`package_release.ps1` 会生成 `release/` 下的 ZIP，且只打包运行所需文件；它不会包含 `data/`、`.git/`、测试数据或本机密钥。

## 项目结构

| 路径 | 用途 |
| --- | --- |
| `desktop.py` | Qt 桌面界面和任务编辑体验 |
| `store.py` | SQLite 持久化、校验和循环任务 |
| `api.py` / `agent_client.py` | 仅本机可用的 Agent API 与客户端 |
| `wechat_sync.py` / `weflow_source.py` | 微信扫描、AI 预览和只读 MCP 适配 |
| `tools/` | 构建运行时、EXE、快捷方式与发行包 |
| `tests/` | 单元、Qt 和 Windows 回归测试 |

## 隐私与安全

- 应用不提供云同步；任务、图片、聊天扫描配置与密钥均保存在本机。
- `data/` 已在 `.gitignore` 中忽略，严禁提交或打包。
- Agent API 仅监听 loopback，并要求 Bearer Token；不要反向代理到公网。
- 微信扫描仅用于你拥有合法访问权的聊天记录；导入内容应在写入前核验。
- 发现安全问题请按 [SECURITY.md](SECURITY.md) 的方式报告，报告中不要附带 Token、微信数据库、聊天内容或真实密钥。

## 贡献与许可

欢迎提交 issue 和 pull request。提交前请运行测试，并避免将个人数据、二进制构建产物或第三方密钥纳入变更；具体规则见 [CONTRIBUTING.md](CONTRIBUTING.md)。

本项目以 [MIT License](LICENSE) 发布。版本变更记录见 [CHANGELOG.md](CHANGELOG.md)。
