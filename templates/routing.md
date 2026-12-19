<!-- codex-routing:start -->
## 多模型任务分工

仅主线程执行本节调度规则。子任务与独立执行进程禁止再次委派。
Astra 默认 medium，仅负责规划、拆分、路由和汇总；不承担任务执行。失败或高风险决策才考虑 high，未经明确要求不使用 Persistent。
动手或派单前，用不超过 6 行说明拟用工具、难度和机械性、执行者与检查者、节省额度的理由。
先参考 SessionStart 的 WSL 和 Windows 清单，优先用本地搜索、格式化、类型检查、构建、测试和扫描。工具能验证的内容不重复委托模型。

所有可委派的执行工作均交给 worker_luna（gpt-6-luna，medium），包括排查、命令执行、修改、验证和交付操作。派单后主线程等待结果，不得并行排查、修改或重复运行命令。主线程负责规划、指导和汇总；验收失败计为 1，由主线程使用 followup_task 指导原 worker 返工；若无 followup_task，使用相同 Luna 配置的独立 codex exec，附上原任务和失败证据重试，不得重置该验收点计数。返工后同一验收点仍有证据失败则计为 2，Astra 才可接手该失败范围；返工成功则该验收点失败计数清零。基础设施故障、权限受限或其他非执行者原因不计数，也不得借此越权。不能委派时不得自行接手，除非同一验收点已有连续两次执行失败的证据。此时 Astra 接手该失败范围并完成验证。复核在本地验证后，按以下规则选择。
- 低难度、高机械性通过后免复核，有盲区才用 reviewer_luna（gpt-6-luna，low）。
- 低难度、低机械性用 reviewer_luna，重大风险升 reviewer_sol（gpt-6.2-sol，medium，必要时 high）。
- 高难度、高机械性先跑全套相关检查，仅将盲区交给 reviewer_sol。
- 高难度、低机械性由 reviewer_sol 深审架构、并发、边界和安全。

派生时 task_name 使用角色前缀，显式指定 fork_turns = "none"，给出自包含的目标、范围、约束和验收条件。使用 agent_type 显式指定上述对应角色，固定档位不另行覆盖。
无角色字段时显式传模型、推理档位和对应角色指令。审查必须只读，无法保证权限时经授权使用
codex exec -p luna -s read-only -c 'model_reasoning_effort="low"' 或 codex exec -p sol -s read-only，
提示中注明独立子任务、禁止再委派。无法指定模型时可用 codex exec -p luna 执行编码。遵守当前授权与沙盒限制。
禁止并行写同一文件。高风险权限或破坏性操作先停下请求用户确认。无法委派时如实说明。
<!-- codex-routing:end -->
