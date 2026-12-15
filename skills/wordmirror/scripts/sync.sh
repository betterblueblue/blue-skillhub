#!/usr/bin/env bash
# 把 wordmirror 允许对外发布的文件白名单同步到各 Agent 客户端的 skills 目录。
# 用法：bash skills/wordmirror/scripts/sync.sh
# 数据（~/.wordmirror/）不进 skill 目录，天然共享，本脚本只管代码/文档版本。
# 只按白名单复制：原型目录、测试、缓存和未知文件都不会被拷到客户端，杜绝真实数据误泄露。
set -e
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
SRC="$ROOT/skills/wordmirror"
DESTS=(
  "$HOME/.agents/skills"
  "$HOME/.claude/skills"
  "$HOME/.cursor/skills-cursor"
  "$HOME/.workbuddy/skills"
)
# 白名单：仅这些顶层条目明确允许对外发布
ALLOW=(SKILL.md README.md LICENSE references scripts assets)
for dest in "${DESTS[@]}"; do
  [ -d "$dest" ] || { echo "跳过（不存在）：$dest"; continue; }
  rm -rf "$dest/wordmirror"          # 整目录替换，防止残留已删除的旧文件
  mkdir -p "$dest/wordmirror"
  for item in "${ALLOW[@]}"; do
    [ -e "$SRC/$item" ] || continue
    cp -R "$SRC/$item" "$dest/wordmirror/"
  done
  # 清掉同步目录里的 Python 缓存
  find "$dest/wordmirror" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true
  echo "同步 wordmirror → $dest（白名单）"
done
echo "完成。源头：$SRC"
