#!/usr/bin/env python3
"""通用的高危操作拦截 Hook。

从标准输入读取 PreToolUse 事件，只拦截数据库结构、权限认证和破坏性命令。
普通源码文件的写入直接放行，避免打扰日常开发。
拦截时退出码为 2，原因写到标准错误；放行时退出码为 0。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator


BLOCK_EXIT = 2
ALLOW_EXIT = 0
DISABLE_ENV = "V2_HIGH_RISK_GUARD_DISABLE"
ALLOW_TEXT_ENV = "V2_HIGH_RISK_ALLOW_TEXT"
STATE_DIR_ENV = "V2_HIGH_RISK_GUARD_STATE_DIR"
STATE_FILE_NAME = "v2_high_risk_guard_consumed.json"

WRITE_TOOLS = {
    "write",
    "edit",
    "multiedit",
    "notebookedit",
    "write_file",
    "edit_file",
    "apply_patch",
    "replace_file_content",
    "multi_replace_file_content",
}

COMMAND_TOOLS = {
    "bash",
    "run_command",
    "powershell",
    "pwsh",
    "shell",
    "execute_command",
}

SQL_SUFFIXES = {".prisma", ".sql"}
MIGRATION_DIRS = {"migrations", "migration", "alembic"}
DB_SCHEMA_DIRS = {"db", "database", "drizzle", "orm", "models"}
DB_SCHEMA_NAMES = {"schema.ts", "schema.js", "models.py"}
TEST_DIR_NAMES = {"tests", "test", "__tests__", "spec", "specs"}
TEST_FILE_PATTERNS = (
    re.compile(r"^.+\.(?:test|spec)\.[^.]+$", re.IGNORECASE),
    re.compile(r"^test_.+\..+$", re.IGNORECASE),
    re.compile(r"^.+_test\.[^.]+$", re.IGNORECASE),
)
DISPLAY_UI_EXTENSIONS = {
    ".tsx",
    ".jsx",
    ".vue",
    ".svelte",
    ".css",
    ".scss",
    ".less",
}
# 只有文件名最后一个词元是纯展示词时才可能豁免，不按目录整目录放行。
DISPLAY_COMPONENT_WORDS = {
    "badge",
    "icon",
    "avatar",
    "tag",
    "chip",
    "label",
    "card",
    "button",
    "pill",
    "skeleton",
}
# 文件名里出现这些词元时，无论末尾是什么展示词都不豁免。
SECURITY_CONTROL_WORDS = {
    "guard",
    "provider",
    "middleware",
    "interceptor",
    "route",
    "router",
    "context",
    "gate",
    "policy",
    "check",
    "verify",
    "login",
    "logout",
    "session",
    "token",
    "auth",
    "authn",
    "authz",
    "rbac",
    "acl",
    "permission",
    "permissions",
    "security",
}
RISK_KEYWORDS = {
    "auth",
    "authn",
    "authz",
    "rbac",
    "permission",
    "permissions",
    "acl",
    "security",
    "role",
    "roles",
}

CONFIRM_ZH_RE = re.compile(
    r"^确认\s*高危(?:\s*[:：]\s*(.+?))?\s*[。.!！]?\s*$",
    re.IGNORECASE,
)
CONFIRM_EN_RE = re.compile(
    r"^CONFIRM[\s-]+HIGH[\s-]*RISK(?:\s*[:：]\s*(.+?))?\s*[。.!！]?\s*$",
    re.IGNORECASE,
)
NEGATION_WORDS = ("不要", "尚未", "拒绝", "禁止", "先别", "不", "没", "别", "未")
STRONG_NEGATION_WORDS = ("不要", "尚未", "拒绝", "禁止", "先别")

DROP_SQL_RE = re.compile(
    r"\bDROP\s+(?:TABLE|DATABASE|SCHEMA|COLUMN)\b", re.IGNORECASE
)
TRUNCATE_RE = re.compile(r"\bTRUNCATE\b", re.IGNORECASE)
ALTER_TABLE_RE = re.compile(r"\bALTER\s+TABLE\b", re.IGNORECASE)
DELETE_FROM_RE = re.compile(r"\bDELETE\s+FROM\b", re.IGNORECASE)
# UPDATE 允许带 schema 前缀和表别名，例如 UPDATE users u SET、
# UPDATE public.users AS u SET。
UPDATE_SET_RE = re.compile(
    r"\bUPDATE\s+(?:ONLY\s+)?[\w.\"`]+(?:\s+(?:AS\s+)?[\w\"`]+)?\s+SET\b",
    re.IGNORECASE,
)
# 角色授权与回收不一定带 ON，GRANT ... TO 和 REVOKE ... FROM 同样属于权限变更。
GRANT_RE = re.compile(r"\bGRANT\b[^;]*\b(?:ON|TO)\b", re.IGNORECASE)
REVOKE_RE = re.compile(r"\bREVOKE\b[^;]*\b(?:ON|FROM)\b", re.IGNORECASE)
WHERE_RE = re.compile(r"\bWHERE\b", re.IGNORECASE)

WINDOWS_DELETE_RE = re.compile(
    r"(?i)(?<![\w.-])(?:remove-item|ri|rd|rmdir|del|erase)(?:\.exe)?\s+([^;&|\n]+)"
)
RM_RE = re.compile(
    r"(?<![\w.-])(?:[^\s;&|()]*/)?rm(?:\.exe)?\s+([^;&|\n]+)",
    re.IGNORECASE,
)
REDIRECT_RE = re.compile(r"(?:[0-9]{0,2})(>>|>)\s*([^\s;&|<>()]+)")
TEE_RE = re.compile(r"(?<![\w.-])tee(?:\.exe)?\b([^;&|\n]*)", re.IGNORECASE)
PS_WRITE_RE = re.compile(
    r"(?i)(?<![\w.-])(?:set-content|out-file|add-content)\b([^;&|\n]*)"
)
INLINE_INTERP_RE = re.compile(
    r"(?i)(?<![\w.-])(?:python[0-9.]*|node|pwsh|powershell)(?:\.exe)?\b"
    r"[^;&|\n]*?\s-(?:c|e|command|encodedcommand)\b"
)
GIT_RE = re.compile(r"(?i)(?<![\w.-])git(?:\.exe)?\b([^;&|\n]*)")
COPY_MOVE_RE = re.compile(
    r"(?i)(?<![\w.-])(?:mv|cp|move-item|copy-item|move|copy)(?:\.exe)?\b([^;&|\n]*)"
)
HEREDOC_RE = re.compile(
    r"(?i)(?<![\w.-])(?:python[0-9.]*|node|bash|sh|pwsh|powershell)(?:\.exe)?\b"
    r"[^\n;|&]*?<<"
)
PS_ENCODED_RE = re.compile(
    r"(?i)(?<![\w.-])(?:pwsh|powershell)(?:\.exe)?\b"
    r"[^\n;|&]*?\s-(?:encodedcommand|enc|ec)(?![\w-])"
)
FIND_DELETE_RE = re.compile(
    r"(?i)(?<![\w.-])find(?:\.exe)?\b[^;&|\n]*\s-delete\b"
)

ORM_RESET_RES = (
    re.compile(r"\bprisma\s+migrate\s+reset\b", re.IGNORECASE),
    re.compile(
        r"\bprisma\s+db\s+push\b[^;&|\n]*--force-reset\b", re.IGNORECASE
    ),
    re.compile(r"\bdrizzle-kit\s+push\b[^;&|\n]*--force\b", re.IGNORECASE),
    re.compile(r"\balembic\s+downgrade\b", re.IGNORECASE),
    re.compile(r"\bsequelize\s+db:migrate:undo\b", re.IGNORECASE),
    re.compile(r"\bknex\s+migrate:rollback\b", re.IGNORECASE),
    re.compile(r"\brails\s+db:(?:drop|reset)\b", re.IGNORECASE),
)

CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")

INLINE_DANGER_TOKENS = (
    "shutil.rmtree",
    "rmsync",
    "rmdirsync",
    "drop table",
    "drop database",
    "truncate",
    "alter table",
)

SINK_TARGETS = {"/dev/null", "/dev/stdout", "/dev/stderr", "nul", "$null"}

GIT_VALUE_OPTIONS = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--super-prefix",
    "--config-env",
    "--exec-path",
}


@dataclass
class Decision:
    """Hook 的处理结果。"""

    code: int
    message: str = ""
    notified: bool = False


@dataclass
class Confirmation:
    """一条用户确认。target 为空表示没有限定具体目标。"""

    target: str | None
    label: str


@dataclass
class Risk:
    """一次高危操作。"""

    reason: str
    display: str
    bind_text: str


def read_stdin_text() -> str:
    """读取标准输入，兼容常见的几种编码。"""

    data = sys.stdin.buffer.read()
    if not data.strip(b"\x00 \t\r\n"):
        return ""

    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16-le", errors="replace").lstrip("\ufeff")
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16-be", errors="replace").lstrip("\ufeff")

    for encoding in ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
        try:
            return data.decode(encoding).lstrip("\ufeff")
        except UnicodeDecodeError:
            continue

    return data.decode(errors="replace").lstrip("\ufeff")


def content_to_text(content: Any) -> str:
    """把消息内容转成纯文本。"""

    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("type") == "text" and isinstance(item.get("text"), str):
                    parts.append(item["text"])
        return "\n".join(part for part in parts if part)
    return ""


def user_text_from_line(obj: dict[str, Any]) -> str | None:
    """从一条对话记录里取出用户消息文本。"""

    if obj.get("isMeta"):
        return None

    message = obj.get("message")
    if isinstance(message, dict):
        role = message.get("role") or obj.get("role") or obj.get("type")
        if role != "user":
            return None
        if message.get("isMeta"):
            return None
        return content_to_text(message.get("content"))

    role = obj.get("role") or obj.get("type")
    if role != "user":
        return None
    return content_to_text(obj.get("content") or obj.get("text"))


def latest_user_message(transcript_path: str | None) -> tuple[int, str] | None:
    """读取对话记录里最新一条真实用户消息，返回行号和文本。"""

    if not transcript_path:
        return None

    path = Path(os.path.expanduser(os.path.expandvars(str(transcript_path))))
    if not path.is_file():
        return None

    latest: tuple[int, str] | None = None
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                text = user_text_from_line(obj)
                if text and text.strip():
                    latest = (line_number, text.strip())
    except OSError:
        return None
    return latest


def parse_confirmations(text: str) -> list[Confirmation]:
    """从一段文本里找出所有合格的确认行。

    确认必须独占一行，并且行首不能有否定词。
    """

    confirmations: list[Confirmation] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = CONFIRM_ZH_RE.match(line) or CONFIRM_EN_RE.match(line)
        if not match:
            continue
        prefix = line[: match.start()].casefold()
        if any(word in prefix for word in NEGATION_WORDS):
            continue
        target = (match.group(1) or "").strip() or None
        if target and any(target.startswith(word) for word in STRONG_NEGATION_WORDS):
            continue
        confirmations.append(Confirmation(target=target, label=line))
    return confirmations


def confirmation_matches(confirmation: Confirmation, risk: Risk) -> bool:
    """判断确认里写的目标是否覆盖本次操作。"""

    if not confirmation.target:
        return True

    needle = confirmation.target.casefold().strip()
    haystack = risk.bind_text.casefold()
    if not needle:
        return False

    # 三个字符以上的目标按整串包含判断。
    if len(needle) >= 3 and needle in haystack:
        return True

    # 只有一个或两个字符时，必须完整等于一个独立路径段或文件名，
    # 避免「确认高危: a b」这种短字母碰巧出现在别的词里就放行。
    if len(needle) < 3:
        return word_token_hit(needle, haystack)

    parts = [part for part in re.split(r"\s+", needle) if part]
    if len(parts) > 1 and all(len(part) >= 3 for part in parts):
        if all(word_token_hit(part, haystack) for part in parts):
            return True
    return False


def word_token_hit(token: str, haystack: str) -> bool:
    """按完整词边界判断词元是否出现在文本里。"""

    pattern = r"(?<![0-9a-zA-Z])" + re.escape(token) + r"(?![0-9a-zA-Z])"
    if re.search(pattern, haystack):
        return True
    return False


def expand_windows_vars(value: str) -> str:
    """补充展开 Windows 的 %VAR% 写法。"""

    return re.sub(
        r"%([^%]+)%",
        lambda match: os.environ.get(match.group(1), match.group(0)),
        value,
    )


def normalize_path(value: str, cwd: Path) -> str:
    """把目标路径转成统一的绝对路径写法。"""

    expanded = expand_windows_vars(value.strip().strip("\"'"))
    expanded = os.path.expandvars(os.path.expanduser(expanded))
    path = Path(expanded)
    if not path.is_absolute():
        path = cwd / path
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        resolved = path
    return resolved.as_posix().replace("\\", "/")


def path_relative_to_cwd(target: str, cwd: Path) -> str:
    """尽量取项目内的相对路径，避免把上级目录名也算进判断。"""

    try:
        return Path(target).relative_to(cwd.resolve(strict=False)).as_posix()
    except (OSError, ValueError):
        return target


def path_tokens(path_text: str) -> set[str]:
    """把路径拆成独立词元，避免 AuthorCard 被误判成 auth。"""

    tokens: set[str] = set()
    for segment in re.split(r"[\\/]+", path_text):
        if not segment:
            continue
        tokens.add(segment.casefold())
        for part in re.split(r"[^0-9a-zA-Z]+", segment):
            if part:
                tokens.add(part.casefold())
        for part in CAMEL_RE.findall(segment):
            if part:
                tokens.add(part.casefold())
    return tokens


def is_test_path(segments: list[str], lowered_name: str) -> bool:
    """判断路径是否属于测试目录或测试文件。"""

    if any(segment.casefold() in TEST_DIR_NAMES for segment in segments[:-1]):
        return True
    return any(pattern.match(lowered_name) for pattern in TEST_FILE_PATTERNS)


def file_stem_tokens(stem: str) -> list[str]:
    """把文件名主干拆成词元，例如 RoleBadge 拆成 role、badge。"""

    tokens: list[str] = []
    for chunk in re.split(r"[^0-9a-zA-Z]+", stem):
        if not chunk:
            continue
        parts = CAMEL_RE.findall(chunk)
        for part in parts or [chunk]:
            tokens.append(part.casefold())
    return tokens


def is_display_ui_path(name: str, suffix: str) -> bool:
    """判断文件名本身是否明确是纯展示组件。

    只按文件名判断，不按 components、ui 这类目录整目录放行。
    末尾词元必须是展示类词，并且文件名里不能出现任何安全或鉴权控制词。
    """

    if suffix not in DISPLAY_UI_EXTENSIONS:
        return False
    # 用原始大小写拆词，RoleBadge 才能拆成 role 和 badge。
    stem = name[: -len(suffix)]
    tokens = file_stem_tokens(stem)
    if not tokens:
        return False
    if tokens[-1] not in DISPLAY_COMPONENT_WORDS:
        return False
    return not any(token in SECURITY_CONTROL_WORDS for token in tokens)


def is_orm_schema_file(segments: list[str], lowered_name: str) -> bool:
    """判断是否是 ORM 的数据库结构文件。"""

    if lowered_name not in DB_SCHEMA_NAMES:
        return False
    return any(segment.casefold() in DB_SCHEMA_DIRS for segment in segments[:-1])


def high_risk_path_reason(normalized: str) -> str | None:
    """判断路径是否属于高危文件，返回中文原因。"""

    segments = [part for part in normalized.split("/") if part]
    if not segments:
        return None

    name = segments[-1]
    lowered_name = name.casefold()
    suffix = Path(name).suffix.lower()

    if suffix in SQL_SUFFIXES:
        return f"数据库结构或 SQL 文件（{suffix}）"
    if any(segment.casefold() in MIGRATION_DIRS for segment in segments[:-1]):
        return "数据库迁移目录里的文件"
    if lowered_name == "schema.rb":
        return "Rails 数据库结构文件（schema.rb）"
    if lowered_name.startswith("drizzle.config."):
        return "Drizzle 数据库配置（drizzle.config.*）"
    if is_orm_schema_file(segments, lowered_name):
        return "ORM 数据库结构文件"

    # 测试代码里的普通文件不拦截，但上面的数据库结构文件仍然拦截。
    if is_test_path(segments, lowered_name):
        return None

    # 文件名明确是纯展示组件时不因为 role、label 这类词元误拦。
    if is_display_ui_path(name, suffix):
        return None

    tokens = path_tokens(normalized)
    for keyword in sorted(RISK_KEYWORDS):
        if keyword in tokens:
            return f"权限或认证相关文件（路径里含有 {keyword}）"

    return None


def short_text(value: str, limit: int = 200) -> str:
    """截短命令或路径，避免一次输出太长。"""

    text = " ".join(value.split())
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def strip_sql_comments(text: str) -> str:
    """去掉 SQL 注释，避免用注释藏掉 WHERE 条件。"""

    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    text = re.sub(r"--[^\n]*", " ", text)
    return text


def normalize_sql_text(command: str) -> str:
    """去掉注释并把换行、多余空白压成单空格。"""

    return re.sub(r"\s+", " ", strip_sql_comments(command))


def windows_delete_is_destructive(arguments: str) -> bool:
    """判断 Windows 删除命令是否带递归或强制参数。"""

    for token in re.findall(r"[^\s]+", arguments):
        lowered = token.casefold()
        if lowered.startswith("/") and 2 <= len(lowered) <= 3:
            letters = lowered[1:]
            if "s" in letters or "f" in letters:
                return True
            continue
        if not lowered.startswith("-"):
            continue
        name = lowered[1:]
        if name.startswith("recurse") or name.startswith("force"):
            return True
        if name in {"r", "f"}:
            return True
    return False


def rm_is_destructive(arguments: str) -> bool:
    """判断 rm 是否带递归参数。"""

    for token in arguments.split():
        lowered = token.casefold()
        if lowered.startswith("--"):
            if lowered.startswith("--recursive"):
                return True
            continue
        if lowered.startswith("-") and len(lowered) > 1:
            if "r" in lowered[1:]:
                return True
    return False


def git_subcommand(arguments: str) -> tuple[str | None, list[str]]:
    """跳过 git 的全局选项，找出真正的子命令。"""

    try:
        tokens = shlex.split(arguments, posix=False)
    except ValueError:
        tokens = arguments.split()

    index = 0
    while index < len(tokens):
        token = tokens[index].strip("\"'")
        if token in GIT_VALUE_OPTIONS:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        return token.casefold(), [item.strip("\"'") for item in tokens[index + 1 :]]
    return None, []


def git_risk_reason(command: str) -> str | None:
    """识别强推、硬重置和强制清理。"""

    for match in GIT_RE.finditer(command):
        subcommand, arguments = git_subcommand(match.group(1))
        if subcommand == "push":
            for token in arguments:
                lowered = token.casefold()
                if lowered in {"--delete", "-d"}:
                    return "删除远端分支"
                if token.startswith(":") and len(token) > 1:
                    return "删除远端分支"
                if lowered in {"--force", "-f", "--force-with-lease", "--force-if-includes"}:
                    return "强制推送 Git 提交"
                if lowered.startswith("--force-with-lease="):
                    return "强制推送 Git 提交"
                if token.startswith("+") and len(token) > 1:
                    return "用 +refspec 强制推送 Git 提交"
        elif subcommand == "reset":
            if any(token.casefold() == "--hard" for token in arguments):
                return "git reset --hard 会丢弃本地改动"
        elif subcommand == "checkout":
            if "." in arguments:
                return "git checkout 会丢弃整个工作区的改动"
        elif subcommand == "restore":
            if "." in arguments:
                lowered = {token.casefold() for token in arguments}
                if "--worktree" in lowered or "--staged" not in lowered:
                    return "git restore 会丢弃整个工作区的改动"
        elif subcommand == "clean":
            for token in arguments:
                lowered = token.casefold()
                if lowered == "--force":
                    return "git clean 会强制删除未跟踪文件"
                if lowered.startswith("-") and not lowered.startswith("--"):
                    if "f" in lowered[1:]:
                        return "git clean 会强制删除未跟踪文件"
    return None


def path_risk_for_text(value: str, cwd: Path) -> str | None:
    """把一段路径文本转成统一路径后判断风险。"""

    normalized = normalize_path(value, cwd)
    return high_risk_path_reason(path_relative_to_cwd(normalized, cwd))


def powershell_write_targets(arguments: str) -> list[str]:
    """取出 Set-Content、Out-File、Add-Content 的写入目标。"""

    tokens = re.findall(r'"[^"]*"|\'[^\']*\'|\S+', arguments)
    targets: list[str] = []
    expecting_path = False
    for token in tokens:
        lowered = token.strip("\"'").casefold()
        if expecting_path:
            targets.append(token)
            expecting_path = False
            continue
        if lowered in {"-path", "-literalpath", "-filepath", "-pspath"}:
            expecting_path = True
            continue
        if lowered.startswith("-"):
            continue
        if not targets:
            targets.append(token)
    return targets


def inline_script_reason(command: str, cwd: Path) -> str | None:
    """检查 python -c / node -e / pwsh -c 这类单行脚本。"""

    if not INLINE_INTERP_RE.search(command):
        return None

    lowered = command.casefold()
    for token in INLINE_DANGER_TOKENS:
        if token in lowered:
            return "单行脚本里包含破坏性操作"

    return danger_path_in_text_reason(command, cwd)


def danger_path_in_text_reason(command: str, cwd: Path) -> str | None:
    """在一整段文本里找出会碰到高危文件的路径。"""

    for match in re.finditer(r"[A-Za-z0-9_.~$%\\/-]{2,300}", command):
        candidate = match.group(0)
        if not any(char in candidate for char in "/\\."):
            continue
        reason = path_risk_for_text(candidate, cwd)
        if reason:
            return f"脚本里会写入高危文件（{reason}）"
    return None


def heredoc_reason(command: str, cwd: Path) -> str | None:
    """检查 heredoc 脚本里是否藏了破坏性操作或高危文件路径。"""

    if not HEREDOC_RE.search(command):
        return None

    lowered = command.casefold()
    for token in INLINE_DANGER_TOKENS:
        if token in lowered:
            return "heredoc 脚本里包含破坏性操作"

    path_reason = danger_path_in_text_reason(command, cwd)
    if path_reason:
        return f"heredoc {path_reason}"
    return None


def copy_move_targets(arguments: str) -> list[str]:
    """取出复制或移动命令的目标路径，兼容常见参数写法。"""

    try:
        tokens = shlex.split(arguments, posix=False)
    except ValueError:
        tokens = arguments.split()

    explicit: list[str] = []
    positional: list[str] = []
    skip_next = False

    for index, raw in enumerate(tokens):
        token = raw.strip("\"'")
        lowered = token.casefold()
        if skip_next:
            skip_next = False
            continue
        if lowered in {"-destination", "-dest"}:
            if index + 1 < len(tokens):
                explicit.append(tokens[index + 1])
                skip_next = True
            continue
        if lowered in {"-path", "-literalpath", "-source"}:
            skip_next = True
            continue
        if lowered.startswith("-"):
            continue
        positional.append(token)

    if explicit:
        return [value.strip("\"'") for value in explicit]
    if len(positional) >= 2:
        return [positional[-1]]
    return []


def high_risk_command_reason(command: str, cwd: Path) -> str | None:
    """判断命令是否属于高危操作，返回中文原因。"""

    sql_text = normalize_sql_text(command)
    if DROP_SQL_RE.search(sql_text):
        return "破坏性的 DROP 语句"
    if TRUNCATE_RE.search(sql_text):
        return "破坏性的 TRUNCATE 语句"
    if ALTER_TABLE_RE.search(sql_text):
        return "直接修改表结构的 ALTER TABLE 语句"
    for segment in sql_text.split(";"):
        if DELETE_FROM_RE.search(segment) and not WHERE_RE.search(segment):
            return "没有 WHERE 条件的 DELETE 语句"
        if UPDATE_SET_RE.search(segment) and not WHERE_RE.search(segment):
            return "没有 WHERE 条件的 UPDATE 语句"
    if GRANT_RE.search(sql_text) or REVOKE_RE.search(sql_text):
        return "权限变更 SQL 语句"

    for pattern in ORM_RESET_RES:
        if pattern.search(command):
            return "ORM 数据库重置或回退命令"

    if PS_ENCODED_RE.search(command):
        return "PowerShell 编码命令无法审计执行内容"

    if FIND_DELETE_RE.search(command):
        return "find -delete 会递归删除文件"

    for match in WINDOWS_DELETE_RE.finditer(command):
        if windows_delete_is_destructive(match.group(1)):
            return "Windows 递归或强制删除命令"

    for match in RM_RE.finditer(command):
        if rm_is_destructive(match.group(1)):
            return "rm 递归删除命令"

    for match in COPY_MOVE_RE.finditer(command):
        for target in copy_move_targets(match.group(1)):
            reason = path_risk_for_text(target, cwd)
            if reason:
                return f"文件覆盖或移动命令会写入高危文件（{reason}）"

    for match in REDIRECT_RE.finditer(command):
        target = match.group(2).strip("\"'")
        if not target or target.casefold() in SINK_TARGETS or target.startswith("&"):
            continue
        reason = path_risk_for_text(target, cwd)
        if reason:
            return f"命令会把内容写入高危文件（{reason}）"

    for match in TEE_RE.finditer(command):
        for token in match.group(1).split():
            if token.startswith("-"):
                continue
            reason = path_risk_for_text(token, cwd)
            if reason:
                return f"命令会把内容写入高危文件（{reason}）"
            break

    for match in PS_WRITE_RE.finditer(command):
        for target in powershell_write_targets(match.group(1)):
            reason = path_risk_for_text(target, cwd)
            if reason:
                return f"命令会把内容写入高危文件（{reason}）"

    inline_reason = inline_script_reason(command, cwd)
    if inline_reason:
        return inline_reason

    heredoc_outcome = heredoc_reason(command, cwd)
    if heredoc_outcome:
        return heredoc_outcome

    return git_risk_reason(command)


def patch_targets(patch_text: str) -> list[str]:
    """从 apply_patch 的补丁内容里取出目标文件路径。"""

    targets: list[str] = []
    patterns = (
        re.compile(r"^\*\*\*\s*(?:Update|Add|Delete)\s+File:\s*(.+?)\s*$", re.MULTILINE),
        re.compile(r"^\*\*\*\s*Move\s+to:\s*(.+?)\s*$", re.MULTILINE),
        re.compile(r"^diff --git a/(.+?) b/(.+?)\s*$", re.MULTILINE),
    )
    for pattern in patterns:
        for match in pattern.finditer(patch_text):
            for group in match.groups():
                value = group.strip()
                if value:
                    targets.append(value)

    for match in re.finditer(r"^(?:---|\+\+\+)\s+(.+?)\s*$", patch_text, re.MULTILINE):
        value = match.group(1).split("\t")[0].strip()
        if not value or value in {"/dev/null", "dev/null"}:
            continue
        if value.startswith(("a/", "b/")):
            value = value[2:]
        targets.append(value)
    return targets


def write_targets(tool_key: str, payload: dict[str, Any]) -> list[str]:
    """取出写文件类工具的目标路径。"""

    targets: list[str] = []
    for key in ("file_path", "notebook_path", "path", "target_file", "filePath"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            targets.append(value)

    if tool_key == "apply_patch":
        for key in ("patch", "input"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                targets.extend(patch_targets(value))

    seen: set[str] = set()
    unique: list[str] = []
    for value in targets:
        if value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def command_text(payload: dict[str, Any]) -> str:
    """取出命令执行类工具的命令文本。"""

    for key in ("command", "CommandLine", "cmd"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, list):
            return " ".join(str(item) for item in value)
    return ""


def tool_payload(event: dict[str, Any]) -> tuple[str, dict[str, Any], Path]:
    """取出工具名、工具参数和当前目录。"""

    tool_name = str(event.get("tool_name") or event.get("toolName") or "")
    payload = event.get("tool_input") or event.get("toolInput") or {}
    if not isinstance(payload, dict):
        payload = {}
    cwd_value = str(event.get("cwd") or os.getcwd())
    cwd = Path(os.path.expanduser(os.path.expandvars(cwd_value)))
    if not cwd.is_absolute():
        cwd = Path(os.getcwd()) / cwd
    return tool_name, payload, cwd


def collect_risks(
    tool_name: str, payload: dict[str, Any], cwd: Path
) -> list[Risk]:
    """收集本次操作里所有高危目标。"""

    tool_key = tool_name.casefold()
    risks: list[Risk] = []

    if tool_key in WRITE_TOOLS:
        for raw_target in write_targets(tool_key, payload):
            normalized = normalize_path(raw_target, cwd)
            relative = path_relative_to_cwd(normalized, cwd)
            reason = high_risk_path_reason(relative)
            if reason:
                risks.append(Risk(reason, relative, f"{relative} {normalized}"))

    elif tool_key in COMMAND_TOOLS:
        command = command_text(payload)
        if command.strip():
            reason = high_risk_command_reason(command, cwd)
            if reason:
                risks.append(Risk(reason, short_text(command), " ".join(command.split())))

    return risks


def state_file_path() -> Path:
    """返回已使用确认的持久化文件路径。"""

    configured = os.environ.get(STATE_DIR_ENV, "").strip()
    base = Path(configured).expanduser() if configured else Path(tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    return base / STATE_FILE_NAME


@contextmanager
def state_lock(path: Path) -> Iterator[None]:
    """用独占文件做简单互斥，避免并发重复放行。"""

    lock_path = path.with_name(path.name + ".lock")
    handle: int | None = None
    deadline = time.monotonic() + 5.0

    while True:
        try:
            handle = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if time.monotonic() > deadline:
                try:
                    lock_path.unlink()
                except OSError:
                    pass
                continue
            time.sleep(0.02)
        except OSError:
            break

    try:
        yield
    finally:
        if handle is not None:
            try:
                os.close(handle)
            except OSError:
                pass
            try:
                lock_path.unlink()
            except OSError:
                pass


def consumption_key(transcript_path: str, line_number: int, content: str) -> str:
    """生成一条用户确认的消费键：规范化路径 + 行号 + 内容摘要。"""

    normalized_path = os.path.normcase(
        os.path.abspath(
            os.path.expanduser(os.path.expandvars(str(transcript_path)))
        )
    ).replace("\\", "/")
    path_digest = hashlib.sha256(normalized_path.encode("utf-8")).hexdigest()
    content_digest = hashlib.sha256(content.strip().encode("utf-8")).hexdigest()
    return f"{path_digest}:{line_number}:{content_digest}"


def try_consume(key: str) -> bool:
    """尝试消费一条确认。返回 False 表示这条确认已经用过。"""

    try:
        path = state_file_path()
        with state_lock(path):
            data: dict[str, Any] = {}
            if path.is_file():
                try:
                    loaded = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data = loaded
                except (OSError, json.JSONDecodeError):
                    data = {}

            consumed = data.get("consumed")
            if not isinstance(consumed, dict):
                consumed = {}
            if key in consumed:
                return False

            consumed[key] = {"used_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
            data["consumed"] = consumed
            temp_path = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            temp_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(temp_path, path)
            return True
    except OSError:
        return True


def confirm_hint(risks: list[Risk]) -> str:
    """给模型一条可以直接转告用户的确认写法。"""

    primary = risks[0]
    return f"确认高危: {short_text(primary.display, 80)}"


def block_message(risks: list[Risk]) -> str:
    """生成默认拦截说明。"""

    primary = risks[0]
    return (
        f"已拦截高危操作：{primary.reason}。\n"
        f"目标：{short_text(primary.display)}\n"
        "这类操作会影响数据结构、权限边界或已有文件，不能静默执行。\n"
        f"确认要继续，请让用户在对话里单独回复「{confirm_hint(risks)}」，"
        "然后重新执行本次操作。\n"
        "一条确认只能放行一次操作，换目标或再次执行都需要重新确认。"
    )


def consumed_message(risks: list[Risk]) -> str:
    """生成确认已被使用时的说明。"""

    return (
        f"已拦截高危操作：{risks[0].reason}。\n"
        "上一条确认已使用，请针对本次操作重新确认。\n"
        f"请让用户在对话里单独回复「{confirm_hint(risks)}」，然后重新执行本次操作。"
    )


def mismatch_message(risks: list[Risk], targets: list[str]) -> str:
    """生成确认目标与本次操作不一致时的说明。"""

    wanted = "、".join(f"「{target}」" for target in targets if target)
    return (
        f"已拦截高危操作：{risks[0].reason}。\n"
        f"用户确认的目标是{wanted or '空白'}，与本次操作目标不符。\n"
        f"如需继续，请让用户在对话里单独回复「{confirm_hint(risks)}」，"
        "然后重新执行本次操作。"
    )


def evaluate(event: dict[str, Any]) -> Decision:
    """根据事件决定放行还是拦截。"""

    if os.environ.get(DISABLE_ENV) == "1":
        return Decision(ALLOW_EXIT)

    tool_name, payload, cwd = tool_payload(event)
    risks = collect_risks(tool_name, payload, cwd)
    if not risks:
        return Decision(ALLOW_EXIT)

    allow_text = os.environ.get(ALLOW_TEXT_ENV, "")
    if allow_text:
        for confirmation in parse_confirmations(allow_text):
            if all(confirmation_matches(confirmation, risk) for risk in risks):
                return Decision(
                    ALLOW_EXIT,
                    f"已收到用户确认（来源：环境变量），本次放行：{risks[0].reason}。",
                    notified=True,
                )

    transcript_value = event.get("transcript_path") or event.get("transcriptPath")
    transcript_path = str(transcript_value) if transcript_value else None
    latest = latest_user_message(transcript_path)
    if latest and transcript_path:
        line_number, content = latest
        confirmations = parse_confirmations(content)
        for confirmation in confirmations:
            if not all(confirmation_matches(confirmation, risk) for risk in risks):
                continue
            key = consumption_key(transcript_path, line_number, content)
            if not try_consume(key):
                return Decision(BLOCK_EXIT, consumed_message(risks))
            return Decision(
                ALLOW_EXIT,
                f"已收到用户确认（来源：对话记录），本次放行：{risks[0].reason}。"
                "该确认已标记为已使用。",
                notified=True,
            )
        if confirmations:
            targets = [item.target for item in confirmations if item.target]
            return Decision(BLOCK_EXIT, mismatch_message(risks, targets))

    return Decision(BLOCK_EXIT, block_message(risks))


def main() -> int:
    if os.environ.get(DISABLE_ENV) == "1":
        return ALLOW_EXIT

    raw = read_stdin_text()
    if not raw.strip():
        return ALLOW_EXIT

    try:
        event = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"[high-risk-guard] 输入不是合法 JSON，本次放行：{exc}\n")
        return ALLOW_EXIT

    if not isinstance(event, dict):
        sys.stderr.write("[high-risk-guard] 输入不是 JSON 对象，本次放行。\n")
        return ALLOW_EXIT

    decision = evaluate(event)
    if decision.notified and decision.message:
        sys.stderr.write(f"[high-risk-guard] {decision.message}\n")
    if decision.code == BLOCK_EXIT:
        sys.stderr.write(f"[high-risk-guard] {decision.message}\n")
    return decision.code


if __name__ == "__main__":
    raise SystemExit(main())
