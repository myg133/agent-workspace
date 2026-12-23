# 平台差异

- Windows：`aw.cmd verify` / `.\aw.ps1 verify`（cmd 自动选 py/python），或 `py -3 scripts\aw.py verify` / `python scripts\aw.py verify`。脚本调用 `SetConsoleOutputCP(65001)`、stdout/stderr 用 UTF-8 errors="replace"；重定向文件不要用 GBK 打开。
- Git for Windows 的 /c/Users/... 由脚本转 C:/Users/...；用 `git rev-parse --path-format=absolute --show-toplevel`，不用带 `Microsoft.PowerShell.Core\FileSystem::` 前缀的 PowerShell pwd。git 调用加 `-c core.quotepath=false`；中文/空格名不要未核对引号就拼接 git ls-files 输出删除。长路径 `git config --global core.longpaths true` + Win32 `LongPathsEnabled=1`。
- migrate 跨盘 temp 会复制+删除，先移出 node_modules/.venv 或 git clean 可再生目录。OneDrive/杀毒/dev server 锁文件时关进程或移出同步目录，--force 不能解锁。core.autocrlf=true 可用；统一 CI 可配 .gitattributes：`* text=auto eol=lf`、`*.cmd text eol=crlf`、`*.ps1 text eol=crlf`。
- macOS/Linux：`./skills/agent-workspace/scripts/aw verify` 或 PATH/软链 `aw verify`；也可 `python3 scripts/aw.py`。MCP 见 [Linux / macOS](mcp.md#linux--macos)：python3、绝对 POSIX cwd、export AW_AGENT_ID。macOS 默认大小写不敏感（`Feature-REQ-001` 与 `feature-REQ-001` 同目录）；CI verify/audit 用完整历史（actions/checkout `fetch-depth: 0`）。
- WSL 避免 /mnt/d 仓库（慢、权限失真），放 ~/code，Windows 从 `\\wsl$\` 访问；遇 dubious ownership：`git config --global --add safe.directory /mnt/d/...`。

通用：`python scripts/aw.py verify --strict`（WARN 失败）、`python scripts/aw.py audit`。
