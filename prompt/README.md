# Prompt 工具箱

这里收录可以直接发给 AI 助手的实用 Prompt。它们不要求安装 Skill，也不依赖某个客户端或插件。

不用先记住所有 Prompt 的名字。找到最接近你当前处境的一项，打开对应文件，复制其中的完整代码块即可。第一次使用这套技能前，先看 [AI 引导装配提示词](setup-blue-skillhub.md)，它会检查你电脑上的客户端，再按实际环境给出装配步骤。

## 按当前情况选择

| 你现在的情况 | 使用哪个 Prompt | 用完以后 |
|---|---|---|
| 已经有项目想法，但不确定架构和技术路线 | [开工前调研开源项目](open-source-project-research.md) | 检查入选项目和推荐方案，确认后再开始开发 |
| 要把已有网站迁移到新技术栈，外观和操作都要保持原样 | [高保真复刻网站](website-replication.md) | 确认页面和交互清单后再实现，用同尺寸截图与主流程验收 |
| 需求改了几轮，担心 AI 仍在执行已经失效的要求 | [需求变更对账](requirement-change-reconciliation.md) | 目标变了就回到 spec-brief；只是改动范围变化就回到 impact-guard |
| 同一个问题反复修改，尝试越来越乱 | [卡住时重新梳理](stuck-reassessment.md) | 有新方向就做一次针对性验证；仍无方向再找外援 |
| 当前模型已经没有新思路，准备换更强的模型接手 | [找外援排障](expert-escalation.md) | 把生成的完整求援指令交给新模型 |
| 当前会话还在，但任务需要跨天或换会话继续 | [跨会话交接](session-handoff.md) | 新会话先读取并核对 HANDOFF.md；同一客户端内续聊优先用客户端自带的 /compact 或会话恢复 |
| 原会话已经丢失，也没有可靠的交接记录 | [无交接恢复现场](workspace-recovery.md) | 用户确认恢复结果后再继续修改 |
| 准备提交，但正式修改、调试残留和原有改动混在一起 | [提交前整理改动](pre-commit-cleanup.md) | 用户确认分类结果后，再决定清理、暂存和提交 |
| 家里网速慢、常掉线，或一有人上传视频通话就卡 | [Wi-Fi 与家庭网络诊断](home-network-diagnostics.md) | 按实测瓶颈一次改一项，用同样的基准复测 |
| Codex / Pi 里的 GPT 说话官话重、爱列清单、不像人聊天，或想把它调成主控大脑 | [Pi / Codex 中文大脑规范（AGENTS.md）](codex-agents-md/AGENTS.md) | 复制到 `~/.pi/agent/AGENTS.md` 或 `~/.codex/AGENTS.md` 并新开会话生效；实测记录见 [GPT-6.2 五轮调优记录](../docs/codex-agents-md-optimization-story.md) 与 [GPT-6.3 替补大脑实测报告](../docs/gpt63-brain-tuning-report.md) |

## 容易选错时看这里

| 两个看起来相近的工具 | 怎么判断 |
|---|---|
| spec-brief / 开工前调研开源项目 | 前者确认“到底要做什么”，后者研究“别人怎么做、我们准备怎么实现” |
| 卡住时重新梳理 / 找外援排障 | 前者让当前会话重新判断，后者为更换模型准备完整材料 |
| 跨会话交接 / 无交接恢复现场 | 前者在旧会话还在时主动交接，后者在没有可靠交接材料时恢复现场 |
| 需求变更对账 / 提交前整理改动 | 前者判断新旧要求是否仍然有效，后者划清哪些改动应该进入提交 |

已经装了技能的话，下面这些事不用再单独写 Prompt：

- 交付前独立验收 → 直接用 [verify-adversarial](../skills/verify-adversarial/SKILL.md)
- 已有项目找重构突破口 → 直接用 [wish-100x](../skills/wish-100x/SKILL.md)；已经定好要改老系统的高危模块 → 用 [impact-guard](../skills/impact-guard/SKILL.md)
- 同一个客户端内续聊 → 优先用客户端自带的 `/compact` 或会话恢复；跨工具或换电脑接手 → 用 [session-handoff.md](session-handoff.md)

## 怎么使用

1. 打开与当前处境对应的文件，先读开头的适用条件，确认没有选错。
2. 复制文件中的完整代码块，替换其中明确标出的占位内容，然后再发给 AI。
3. Prompt 如果生成了给新会话使用的指令，把生成结果原样交给新会话；不要把原始“生成指令 Prompt”错发过去。
4. 涉及修改、清理、暂存或提交时，先看 AI 的检查结果，再单独确认实际操作。使用 Prompt 本身不代表已经授权写文件。

这些 Prompt 按需选用，不是必须依次执行的流程。开发场景的完整路线见仓库首页的 [怎么用](../README.md#怎么用)。
