# Antigravity + T3 Code 本机适配

这份文档只讲本机怎么用。V2 的技能正文不绑定具体客户端，这里补上模型、委派和验收工具的对应关系。

## 角色分工

主代理大脑跑在 Antigravity 的强推理模型上，例如 Gemini 4 Neon。它负责 `spec-brief`、拆波、代码评审和最终验收。需要改代码时，它把清楚的活派给子代理，不自己逐文件写普通业务代码。

施工子代理通过 T3 Code 的 `delegate_task` 派发，线路走本地多模型网关（Codex / Claude Code 通道）。这里的 `orchestrator_capabilities` 和 `delegate_task` 都是 T3 Code 编排层提供的跨模型工具名；如果直接在标准 Antigravity 里单独使用（不经过 T3 Code），对应的原生子代理工具是 `invoke_subagent` 和 `send_message`。另外，各技能 frontmatter 里的 `allowed-tools` 沿用 Claude Code 标准字段名，其他客户端按等价工具理解执行即可。模型按活分配：

- 复杂后端、脚本、数据库相关任务：高性价比主力编码模型（如 DeepSeek Flash 系列）。
- 前端页面、单测、文档、小修：极速低成本模型（如免费或轻量 Flash 模型）。
- 模型名以网关当天实际可用的为准，不要照抄旧记录。

全局规则（例如 `GEMINI.md`）管主代理怎么对用户说话、什么时候确认。`skills/wave-dispatch/references/worker-rules.md` 管子代理怎么改文件、怎么报证据。两边互补，不重复写一遍。

## 委派步骤

1. 先调一次 `orchestrator_capabilities`，核对当前可用模型、provider 和参数。没有的模型直接换，不要硬派。
2. 按 `WAVES.md` 写好独占目录和文件清单。同一波次内各任务的写入范围不能重叠，同一文件不能同时分给同波的两个子代理（不同波次串行执行，可以改同一文件）。
3. 同波独立子任务优先按需使用 `isolation: "worktree"`；需要独立分支或重构建时必用。共享工作区并行时，子代理只跑轻量隔离检查，不碰共享构建目录和测试库，也不抢共享端口。
4. 每份任务书末尾原样粘贴 `skills/wave-dispatch/references/worker-rules.md`，不改写、不删条目。
5. 用 `delegate_task` 并行派发同一波内互不重叠的任务。主代理在子代理回报后亲手复跑关键命令，口头“已通过”只当线索。
6. 每批任务完成后的共享文件统一修改遵循主代理不亲手写业务代码的规则：由主代理串行派 1 个集成子代理按精确清单完成，主代理亲手复跑全量验证。
7. 子代理说需求不清、要动清单外文件时，先补说明或改派工单，别让它自己猜。

T3 Code / Codex 子代理不会触发 Claude Code 的 `PreToolUse` Hook。改老系统高危项时，必须先由主代理在对话里向用户拿到明确拍板，再以最小允许文件清单串行派发，不能指望 Hook 自动拦住。

## 验收工具

`verify-adversarial` 在本机按下面方式实测：

- 网页端前端页面：优先用 `ego-browser` 在隔离 Space 里真点增删改查，顺手查计算样式和控制台错误，用完回收 Space。不用 `cua-driver` 的 `browser_*` 抢占普通浏览器。
- 非浏览器桌面软件（Windows/macOS/Linux 原生客户端或本地工具窗口）：统一用 `cua-driver`（MCP/CLI）后台驱动，读取无障碍树、模拟点击输入并从最新窗口状态核对结果。涉及网页与本地软件联动的跨端流程，把 `ego-browser` 和 `cua-driver` 串起来验收。
- 后端和数据库：用命令行打真实接口、查真库，读真实响应和表数据。只读代码不算验收。
- 越权、并发和不可逆操作：用能复现的命令或脚本实际跑一遍，失败证据留下来，再判断要不要进入下一轮修复。

## 和全局规则的关系

`GEMINI.md`、`CLAUDE.md` 这类全局规则约束主代理对用户的行为，例如先问业务取舍、高危写入先确认。`worker-rules.md` 只给子代理看，内容是文件边界、查原定义、真证据、写平实中文、自检完就停。主代理不要把整份全局规则塞进子代理任务书，也不要用全局规则代替 worker-rules。
