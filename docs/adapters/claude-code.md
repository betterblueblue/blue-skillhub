# Claude Code 适配指南

这份文档只讲 Claude Code 上怎么把这套技能用起来。技能正文不绑定客户端，按下面的对应关系配置即可。

## 角色与模型分层
主会话是大脑，建议用旗舰模型（例如 Claude Opus）。它负责用 `/spec-brief` 对齐需求、分批拆任务、评审和最终验收，不自己逐文件写普通业务代码。

编码、测试和文档通过 Claude Code 原生 `Agent` 工具派子代理：

- 复杂后端、接口、数据库、脚本：Sonnet 级别模型。
- 单元测试、文档、小修：Haiku 级别模型。

主会话只给子代理当前任务的契约、文件边界和验收标准；子代理交回结果后，主会话亲手复跑关键命令。

## 把大脑规则装进 `CLAUDE.md`
复制 `shared/brain-rules.md`（或已安装的 `skills/ask-blue/references/brain-rules.md`）到项目的 `CLAUDE.md`，按本机实际模型名填好“大脑模型 / 子代理模型”两项即可。已有规则文件时只追加，不覆盖内容。只用一种模型时按 `WAVES.md` 里的批次顺序逐批执行，每批由主会话跑回归命令，共享文件仍由每批任务完成后的统一合并步骤修改。

## 并行隔离与派工
同一批里互不重叠的任务，用 `Agent` 的 `isolation: "worktree"` 给每个子代理单独工作目录；两个子代理不能同时改一个文件、占用同一个测试库或端口。每份任务书末尾原样粘贴 `skills/wave-dispatch/references/worker-rules.md`。

## 高危 Hook 接入
在项目 `.claude/settings.json` 里加这一段，作为 `PreToolUse` Hook 拦住数据库结构、权限认证和破坏性命令：

按插件方式安装时，命令写成插件根目录变量：

```json
{
  "hooks": {"PreToolUse": [{"matcher": "Edit|Write|Bash", "hooks": [{"type": "command", "command": "python \"${CLAUDE_PLUGIN_ROOT}/skills/impact-guard/hooks/high-risk-guard.py\""}]}]}
}
```

如果是手动把技能复制到 `~/.claude/skills/` 安装，就把命令里的路径换成实际绝对路径，例如 `python "/你的用户目录/.claude/skills/impact-guard/hooks/high-risk-guard.py"`。不要在业务项目里写相对路径，因为 Hook 运行时的工作目录是业务项目根目录。Windows 用 `python`，macOS/Linux 用 `python3`，替换命令里的解释器名即可。

## 验收工具

前端网页用 Playwright 或当前能用的浏览器自动化工具真点关键路径，核对控制台没有报错；没有工具时按 `verify-adversarial` 降级给人机点检清单，请用户点 3～5 步并回传现象，不把单测通过当界面通过。后端和数据库用 Bash 实跑命令，真实接口响应、数据库结果和退出码摘录都写进 `VERIFY.md`。
