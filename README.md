# Codex CLI 原生多模型任务分工

在 WSL2 中使用同一份 Codex 登录状态。按难度选择执行模型，检查优先使用本地工具。调度依赖全局指令和 CLI 暴露的代理能力，无法保证每次任务都按预期分派或节省固定比例的额度。

| 用途 | 模型 | 推理强度 | 权限 |
| --- | --- | --- | --- |
| 主线程 | gpt-6.3-astra | medium | 工作区写入 |
| worker_luna | gpt-6-luna | medium | 工作区写入 |
| worker_sol | gpt-6.2-sol | medium | 工作区写入 |
| reviewer_luna | gpt-6-luna | low | 只读 |
| reviewer_sol | gpt-6.2-sol | medium | 只读 |

## 调度约束

主线程在操作前规划一次。单项微调和简单查询直接做。可逐项核验的批量任务（如多份报告改名、转 PDF 和核对名单）即使脚本很短也整批交给 Luna，包含工具探测、执行、校验和汇总。DeepSeek Flash 处理独立的中等难度工作。公开脱敏摘要使用公开模式。获用户授权并本机启用代码模式后，常规函数、脚本和业务逻辑可用脱敏片段优先调用一次。Sol 负责困难及高风险实现，包括状态、奖励、存档兼容和隔离回归。Astra 仅负责极难且无法通过既有机制解决的核心。

混合任务先找可独立验收的边界，仅在拆分有净收益时按档合并。例如，图标和资源校验及分页实现交 Luna，20 人存档迁移、奖励状态、新旧兼容和隔离回归交 Sol。若既有机制无法解释存档格式，Astra 仅负责逆向推导格式，并把格式约定交给 Sol 实施迁移。明确文件归属，避免并行修改同一文件。

单一任务最多一次额外调用，混合任务默认最多两次，均合计原生派单和外部调用。当前模型承担匹配部分。派生能力按会话工具实际开放的角色和模型参数判断。若专用角色未暴露但支持显式指定模型，可用通用 worker 指定目标模型。档位缺失只回退受影响的部分，并说明原因及实际执行者。仅在用户明确要求时安排只读复核。

这是会话指令，无法强制切换当前主模型或保证额度。对大量同类小任务，可在启动时直接选 Luna，避免先启动强模型。仅在宿主提供目标模型时使用该档。

Flash 通过固定的 `https://api.deepseek.com/chat/completions` 发送单次 HTTPS 请求，禁止重定向或重试。第三方只接收标准输入中提交的文本，无法直接读取或修改本地文件，也无终端权限。使用 `python3 -I "${CODEX_HOME:-$HOME/.codex}/scripts/flash.py" --public` 提交最多 4000 字符的公开 UTF-8 文本，回复上限 1024 tokens。

代码模式默认关闭。取得用户对外发脱敏代码片段的授权后，在执行 Python 的 WSL 用户家目录手动创建空文件 `~/.codex/flash-sanitized-code.enabled`，权限设为 `0600`，删除文件即可关闭。用 `python3 -I "${CODEX_HOME:-$HOME/.codex}/scripts/flash.py" --sanitized-code` 从标准输入提供任务和不超过 6000 字节的最小 UTF-8 片段。回复上限 2048 tokens。发送前人工去除个人信息、密钥密码、真实数据、存档、名单、原始文件、日志及会话。自动筛查只拦截部分明显敏感信息。当前会话审核建议，再写入本地并验证。模型返回的命令不得自动执行。

仅在允许联网的环境中通过安全凭据管理方式提供环境变量 `DEEPSEEK_API_KEY`。WSL 中未设置该变量时，可读取 Windows 当前用户的 DPAPI 加密文件 `%LOCALAPPDATA%\CodexRouting\flash.dpapi`（CurrentUser、ASCII、无附加熵）。标准输出只返回包含 `untrusted_text` 的 JSON。标准错误只报告请求模型、任务类别、状态、HTTP 状态、失败原因及 API 报告的 token 数，未返回的值显示为 `null`。未配置或失败时退出码为 2，由当前会话续做。DeepSeek 独立计费。

## 安装

准备 WSL2、Bash、GNU coreutils、bubblewrap、Python 3.11+ 和 Codex CLI 0.177.1+。先用 codex login 登录。安装器会核对模型目录与所需档位。已在 CLI 0.179.0 验证。

**影响范围为当前 CODEX_HOME，默认是 ~/.codex。** 安装会将默认沙盒设为 workspace-write，关闭工作区沙盒联网，审批改为 on-request。原先只读的默认配置也会改变。安装前请审阅脚本和 templates。以下命令在仓库根目录执行。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest
.venv/bin/python install.py
```

若系统未安装 venv，可先安装对应 Python 版本的 venv 包。也可使用隔离依赖目录。

```bash
python3 -m pip install --target .deps -r requirements.txt
PYTHONPATH="$PWD/.deps" python3 install.py
```

启动新会话，在 `/hooks` 中审阅并信任 SessionStart。重启或恢复会话后检查 `cache/local-tools.txt` 的更新时间。脚本只查 PATH，不运行探测到的程序。Windows 互操作未开启时可只使用 Linux 工具。缓存包含本机路径，请勿公开。

## 验收与回退

- 使用 `codex debug prompt-input` 在本机检查会话工具实际暴露的 agent_type 和模型参数。输出可能含私人信息，请勿上传。
- 试做字段重命名和并发审查，使用 `/subagents` 查看角色，用 `/status` 观察用量。主线程和子代理共用工作树，避免同时编辑同一文件。
- 默认使用 `[agents]` 的 max_depth = 1、max_concurrent_threads_per_session = 3。若另设 V2 的同名并发上限，计入主线程时需用 4 才能容纳 1 主 3 子。
- 若没有角色选择字段，可手动使用 `codex exec -p luna "独立子任务，禁止再委派。完成指定修改"` 或 `codex exec -p sol -s read-only "独立子任务，禁止再委派。审查当前差异"`。审查时显式指定只读。
- 安装器合并 config.toml、luna.config.toml、sol.config.toml、hooks.json 和 AGENTS.md，替换四个同名 agents 文件、scripts/flash.py和 scripts/detect-local-tools.sh。Codex 在 `/hooks` 信任状态写入的 `[hooks.state]` 会保留；遇到真正的内联 hooks 或旧 profiles 时先停止，避免丢失已有规则。
- 有改动的既有文件在同目录保留 .bak.时间戳 副本。严格校验失败时自动回滚。工具探测在安装后独立执行，失败可再次运行脚本。手动撤销时关闭相关会话，恢复安装前对应备份，移除本次新增且未再修改的文件。请勿分享备份、认证文件、日志或工具缓存。
