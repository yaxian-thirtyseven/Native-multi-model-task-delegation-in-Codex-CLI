# Codex CLI 原生多模型任务分工

在 WSL2 中使用同一份 Codex 登录状态。Astra 负责规划，Luna 执行，检查优先使用本地工具。调度依赖全局指令和 CLI 暴露的代理能力，无法保证每次任务都按预期分派或节省固定比例的额度。

| 用途 | 模型 | 推理强度 | 权限 |
| --- | --- | --- | --- |
| 主线程 | gpt-6.3-astra | medium | 工作区写入 |
| worker_luna | gpt-6-luna | medium | 工作区写入 |
| reviewer_luna | gpt-6-luna | low | 只读 |
| reviewer_sol | gpt-6.2-sol | medium | 只读 |

## 调度约束

Astra 只负责规划、拆分、路由和汇总；编码任务优先交给 worker_luna。同一验收点第一次确有失败计为 1，应指导原执行者返工；第二次连续失败才由 Astra 接手，成功后失败计数清零。权限或基础设施问题不计入失败次数。创建子任务时，`task_name` 使用角色前缀（如 `worker_luna_`）。这些内容是给 Codex 的指令约束，不是运行时硬限流，实际遵循情况取决于模型与 CLI。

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

- 使用 `codex debug prompt-input` 在本机检查 agent_type 是否列出三个角色。输出可能含私人信息，请勿上传。
- 试做字段重命名和并发审查，使用 `/subagents` 查看角色，用 `/status` 观察用量。主线程和子代理共用工作树，避免同时编辑同一文件。
- 默认使用 `[agents]` 的 max_depth = 1、max_concurrent_threads_per_session = 3。若另设 V2 的同名并发上限，计入主线程时需用 4 才能容纳 1 主 3 子。
- 若没有角色选择字段，可手动使用 `codex exec -p luna "独立子任务，禁止再委派。完成指定修改"` 或 `codex exec -p sol -s read-only "独立子任务，禁止再委派。审查当前差异"`。审查时显式指定只读。
- 安装器合并 config.toml、luna.config.toml、sol.config.toml、hooks.json 和 AGENTS.md，替换三个同名 agents 文件和 scripts/detect-local-tools.sh。Codex 在 `/hooks` 信任状态写入的 `[hooks.state]` 会保留；遇到真正的内联 hooks 或旧 profiles 时先停止，避免丢失已有规则。
- 有改动的既有文件在同目录保留 .bak.时间戳 副本。严格校验失败时自动回滚。工具探测在安装后独立执行，失败可再次运行脚本。手动撤销时关闭相关会话，恢复安装前对应备份，移除本次新增且未再修改的文件。请勿分享备份、认证文件、日志或工具缓存。
