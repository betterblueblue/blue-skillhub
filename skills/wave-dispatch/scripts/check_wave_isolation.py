#!/usr/bin/env python3
"""检查 WAVES.md 里同一波次内各任务的独占写入范围是否冲突。

同一个波次里的任务会并行执行，所以它们的写入范围不能重叠。
不同波次之间是串行集成的，允许改同一个文件。
"""

from __future__ import annotations

import argparse
import fnmatch
import posixpath
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path


WAVE_HEADING = re.compile(
    r"^##\s+(?:Wave\s*(\d+)|第\s*(\d+)\s*波)(.*)$",
    re.IGNORECASE,
)
TASK_HEADING = re.compile(r"^###\s+(.+?)\s*$")
WRITE_LINE = re.compile(
    r"^[-*]\s*(?:\*\*|__)?独占写入(?:\*\*|__)?\s*[:：]\s*(.*)$"
)
INDENTED_BULLET = re.compile(r"^\s+[-*]\s+(.*)$")
SHARED_HEADING = re.compile(r"^##\s+共享文件")
WILDCARD_CHARS = ("*", "?", "[")
EMPTY_MARKERS = {"无", "只读", "空", "没有", "none", "-", "—"}
PATH_SPLIT_RE = re.compile(r"[,，、;；]+")
PATH_TOKEN_SPLIT_RE = re.compile(r"\s+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
BRACKET_RE = re.compile(r"[\uff08(]([^\uff08\uff09()]*)[\uff09)]")
CODE_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
RECURSIVE_WILDCARD = "**"


@dataclass
class Task:
    """一个波次里的任务。"""

    wave: int
    title: str
    line_no: int
    paths: list[str] = field(default_factory=list)
    has_write_line: bool = False
    declared_empty: bool = False


@dataclass
class Wave:
    """按编号合并后的波次。"""

    number: int
    title: str
    tasks: list[Task] = field(default_factory=list)


@dataclass
class Report:
    """检查结果。"""

    conflicts: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return bool(self.conflicts or self.errors)


def normalize_path(raw: str) -> str:
    """把路径统一成用正斜杠表示，并规约掉 . 和 .. 段。"""

    path = raw.strip().strip("`").strip()
    path = path.replace("\\", "/")
    path = re.sub(r"/+", "/", path)
    path = path.strip()
    if not path:
        return ""

    leading_slash = path.startswith("/")
    normalized = posixpath.normpath(path.lstrip("/") if leading_slash else path)
    if normalized in {".", ""}:
        return ""

    if normalized == ".." or normalized.startswith("../"):
        # 越出项目根的路径保留原样，让冲突检查能看见它。
        return path

    if leading_slash:
        normalized = "/" + normalized
    return normalized


def clean_path_item(raw: str) -> str:
    """清理表格或列表里的一项路径。"""

    item = raw.strip().strip("`").strip()
    item = item.strip("，,、;；。").rstrip(".").strip()
    return normalize_path(item)


def looks_like_path(value: str) -> bool:
    """判断一个没有反引号的片段是否像路径，用来丢掉中文说明文字。"""

    if not value:
        return False
    if not CJK_RE.search(value):
        return True
    return bool(re.search(r"[/.*?\[\]]", value))


def strip_bracket_remarks(text: str) -> str:
    """去掉括号里的补充说明，反引号里的内容保持原样。

    写成「`src/api/user.ts`（参考 docs/api.md 接口）」时，括号里只是说明，
    里面的 docs/api.md 不是本任务的写入范围。
    """

    placeholders: dict[str, str] = {}

    def protect(match: re.Match[str]) -> str:
        key = f"\x00{len(placeholders)}\x00"
        placeholders[key] = match.group(0)
        return key

    masked = re.sub(r"`[^`]*`", protect, text)

    def drop(match: re.Match[str]) -> str:
        inner = match.group(1)
        if CJK_RE.search(inner) or re.search(r"\s", inner):
            return " "
        return match.group(0)

    previous = None
    while previous != masked:
        previous = masked
        masked = BRACKET_RE.sub(drop, masked)

    for key, value in placeholders.items():
        masked = masked.replace(key, value)
    return masked


def mask_code_blocks(text: str) -> str:
    """把 ``` 或 ~~~ 围起来的代码内容换成空行，行号保持不变。"""

    masked: list[str] = []
    in_code_block = False
    for line in text.splitlines():
        if CODE_FENCE_RE.match(line):
            in_code_block = not in_code_block
            masked.append("")
            continue
        masked.append("" if in_code_block else line)
    return "\n".join(masked)


def split_inline_paths(text: str) -> list[str]:
    """从一行文字里取出路径，反引号路径和裸路径都要保留。"""

    result: list[str] = []
    text = strip_bracket_remarks(text)
    for chunk in PATH_SPLIT_RE.split(text):
        chunk = chunk.strip()
        if not chunk:
            continue

        candidates: list[str] = []
        if "`" in chunk:
            candidates.extend(re.findall(r"`([^`]+)`", chunk))
            leftover = re.sub(r"`[^`]*`", " ", chunk)
            for token in PATH_TOKEN_SPLIT_RE.split(leftover):
                token = token.strip()
                if token and looks_like_path(token):
                    candidates.append(token)
        else:
            candidates.extend(PATH_TOKEN_SPLIT_RE.split(chunk))

        for candidate in candidates:
            path = clean_path_item(candidate)
            if not path or path.casefold() in EMPTY_MARKERS:
                continue
            if path not in result:
                result.append(path)
    return result


def is_explicit_empty(text: str) -> bool:
    """判断文字是否明确声明了无或只读。"""

    cleaned = text.strip().strip("`").strip("，,、;；。.").casefold()
    if not cleaned:
        return False
    if cleaned in EMPTY_MARKERS:
        return True
    return cleaned.startswith(("无", "只读", "没有"))


def is_empty_marker(text: str) -> bool:
    """判断这一项是否为空或者明确写成无、只读。"""

    cleaned = text.strip().strip("`").strip("，,、;；。.")
    return not cleaned or is_explicit_empty(text)


def parse_shared_paths(text: str) -> list[str]:
    """读取「## 共享文件清单」小节里列出的共享文件。"""

    paths: list[str] = []
    in_section = False
    for line in mask_code_blocks(text).splitlines():
        if re.match(r"^##\s+", line):
            in_section = bool(SHARED_HEADING.match(line))
            continue
        if not in_section:
            continue
        bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
        if not bullet:
            continue
        item = bullet.group(1).strip()
        if is_empty_marker(item):
            continue
        for path in split_inline_paths(item):
            if path not in paths:
                paths.append(path)
    return paths


def parse_waves(text: str) -> tuple[dict[int, Wave], list[str]]:
    """解析 WAVES.md，返回按编号合并的波次和解析错误。"""

    waves: dict[int, Wave] = {}
    errors: list[str] = []
    current_wave: Wave | None = None
    current_task: Task | None = None
    lines = mask_code_blocks(text).splitlines()
    index = 0

    while index < len(lines):
        line = lines[index]
        wave_match = WAVE_HEADING.match(line)
        if wave_match:
            number = int(wave_match.group(1) or wave_match.group(2))
            title = line.strip().lstrip("#").strip()
            current_wave = waves.get(number)
            if current_wave is None:
                current_wave = Wave(number=number, title=title)
                waves[number] = current_wave
            current_task = None
            index += 1
            continue

        if line.startswith("## "):
            current_wave = None
            current_task = None
            index += 1
            continue

        task_match = TASK_HEADING.match(line)
        if task_match:
            title = task_match.group(1).strip()
            if current_wave is None:
                errors.append(f"第 {index + 1} 行的任务「{title}」出现在任何波次之外。")
                current_task = None
            else:
                current_task = Task(
                    wave=current_wave.number,
                    title=title,
                    line_no=index + 1,
                )
                current_wave.tasks.append(current_task)
            index += 1
            continue

        if current_task is not None:
            write_match = WRITE_LINE.match(line.strip())
            if write_match:
                current_task.has_write_line = True
                rest = write_match.group(1).strip()
                if is_explicit_empty(rest):
                    current_task.declared_empty = True
                elif rest:
                    current_task.paths.extend(split_inline_paths(rest))

                next_index = index + 1
                while next_index < len(lines):
                    bullet_match = INDENTED_BULLET.match(lines[next_index])
                    if not bullet_match:
                        break
                    bullet_text = bullet_match.group(1).strip()
                    if is_explicit_empty(bullet_text):
                        current_task.declared_empty = True
                    else:
                        for path in split_inline_paths(bullet_text):
                            if path not in current_task.paths:
                                current_task.paths.append(path)
                    next_index += 1
                index = next_index
                continue

        index += 1

    return waves, errors


def has_wildcard(path: str) -> bool:
    return any(char in path for char in WILDCARD_CHARS)


def is_recursive_pattern(path: str) -> bool:
    """判断通配符是否会跨目录匹配。"""

    return RECURSIVE_WILDCARD in path


def wildcard_prefix(path: str) -> str:
    """取通配符前面的目录前缀。"""

    positions = [path.find(char) for char in WILDCARD_CHARS if char in path]
    prefix = path[: min(positions)] if positions else path
    return prefix.rstrip("/")


def split_segments(path: str) -> list[str]:
    """把路径拆成层级片段，忽略空片段。"""

    return [part for part in path.split("/") if part]


def segment_patterns_overlap(first: str, second: str) -> bool:
    """判断两个路径片段是否可能命中同样的名字。"""

    first_wild = has_wildcard(first)
    second_wild = has_wildcard(second)
    if first_wild and second_wild:
        return True
    if first_wild:
        return fnmatch.fnmatchcase(second, first)
    if second_wild:
        return fnmatch.fnmatchcase(first, second)
    return first == second


def static_name_prefix(name: str) -> str:
    """取文件名模式里第一个通配符之前的静态前缀。

    例如 user*.ts 的静态前缀是 user，order*.ts 的静态前缀是 order。
    """

    positions = [name.find(char) for char in WILDCARD_CHARS if char in name]
    if not positions:
        return name
    return name[: min(positions)]


def extension_suffix(pattern: str) -> str:
    """从通配符模式的最后一段里取出扩展名限制。

    例如 src/**/*.ts 返回 .ts，src/** 和 src/* 没有扩展名限制时返回空串。
    """

    last = pattern.rsplit("/", 1)[-1]
    positions = [last.find(char) for char in WILDCARD_CHARS if char in last]
    if positions:
        dot = last.find(".", min(positions))
    else:
        dot = last.rfind(".")
    if dot < 0:
        return ""
    return last[dot:]


def suffixes_overlap(first: str, second: str) -> bool:
    """判断两个扩展名限制是否可能命中同一个文件名。"""

    if not first or not second:
        return True
    first_lower = first.casefold()
    second_lower = second.casefold()
    return (
        first_lower == second_lower
        or first_lower.endswith(second_lower)
        or second_lower.endswith(first_lower)
    )


def prefixes_overlap(first: str, second: str) -> bool:
    """判断两个目录前缀是否落在同一条目录链上。"""

    if not first or not second:
        return True
    return (
        first == second
        or first.startswith(second + "/")
        or second.startswith(first + "/")
    )


def path_satisfies_suffix(path: str, suffix: str) -> bool:
    """判断路径是否可能符合模式要求的扩展名。"""

    name = path.rsplit("/", 1)[-1]
    if not suffix:
        return True
    if "." not in name:
        # 没有扩展名通常表示目录，目录里仍可能有符合要求的文件。
        return True
    return name.casefold().endswith(suffix.casefold())


def single_level_covers(pattern: str, path: str) -> bool:
    """判断单层通配符是否覆盖一条普通路径。

    单层通配符只覆盖父目录下的直接子项，例如 src/*.config.ts 可以命中
    src/vite.config.ts，但不会命中 src/pages/home.tsx。
    """

    pattern_segments = split_segments(pattern)
    path_segments = split_segments(path)
    if not pattern_segments or not path_segments:
        return False

    # 路径是模式所在目录或它的上级目录时，整棵子树都算被占用。
    if len(path_segments) < len(pattern_segments):
        if all(
            fnmatch.fnmatchcase(value, part)
            for value, part in zip(path_segments, pattern_segments)
        ):
            return True

    # 把路径的每一级前缀整段拿去和模式比较。
    if len(path_segments) >= len(pattern_segments):
        prefix = path_segments[: len(pattern_segments)]
        if all(
            fnmatch.fnmatchcase(value, part)
            for value, part in zip(prefix, pattern_segments)
        ):
            return True
    return False


def recursive_covers(pattern: str, path: str) -> bool:
    """判断含 ** 的通配符是否覆盖一条普通路径。"""

    prefix = wildcard_prefix(pattern)
    suffix = extension_suffix(pattern)
    if not prefix or path == prefix or path.startswith(prefix + "/"):
        return path_satisfies_suffix(path, suffix)
    if prefix.startswith(path + "/"):
        # 路径是模式所在目录或它的上级目录。
        return True
    return False


def wildcard_covers_path(pattern: str, path: str) -> bool:
    """判断通配符是否覆盖一条普通路径。"""

    if is_recursive_pattern(pattern):
        return recursive_covers(pattern, path)
    return single_level_covers(pattern, path)


def single_level_patterns_overlap(first: str, second: str) -> bool:
    """判断两条单层通配符之间是否可能重叠。"""

    first_segments = split_segments(first)
    second_segments = split_segments(second)
    if not first_segments or not second_segments:
        return False

    if len(first_segments) == len(second_segments):
        if not all(
            segment_patterns_overlap(left, right)
            for left, right in zip(first_segments[:-1], second_segments[:-1])
        ):
            return False
        # 同一目录下的两个文件名模式，静态前缀互不为对方前缀时不可能命中同一个文件。
        first_prefix = static_name_prefix(first_segments[-1])
        second_prefix = static_name_prefix(second_segments[-1])
        if (
            first_prefix
            and second_prefix
            and not (
                first_prefix.startswith(second_prefix)
                or second_prefix.startswith(first_prefix)
            )
        ):
            return False
        return suffixes_overlap(extension_suffix(first), extension_suffix(second))

    # 层级不同时，较浅的模式会把较深模式的上级目录名也当成候选。
    if len(first_segments) < len(second_segments):
        shallow, deep = first_segments, second_segments
    else:
        shallow, deep = second_segments, first_segments
    deep_parent = deep[:-1]
    if len(deep_parent) < len(shallow):
        return False
    return all(
        segment_patterns_overlap(left, right)
        for left, right in zip(shallow, deep_parent[: len(shallow)])
    )


def single_level_vs_recursive_overlap(single: str, recursive: str) -> bool:
    """判断单层通配符和跨目录通配符是否可能覆盖同一个文件。

    单层通配符只覆盖父目录下的直接子项。例如 src/*.config.ts 覆盖的是
    src 目录下的直接子文件，不会覆盖 src/pages 及其子目录里的文件，
    所以它和 src/pages/**/*.ts 不冲突。
    """

    single_segments = split_segments(single)
    if not single_segments:
        return False
    if not suffixes_overlap(extension_suffix(single), extension_suffix(recursive)):
        return False

    parent_segments = single_segments[:-1]
    recursive_segments = split_segments(wildcard_prefix(recursive))

    if not recursive_segments:
        # ** 模式从项目根目录开始，整棵目录树都在它的范围里。
        return True

    if len(recursive_segments) <= len(parent_segments):
        return all(
            segment_patterns_overlap(left, right)
            for left, right in zip(recursive_segments, parent_segments)
        )

    # ** 模式的静态前缀落在单层模式父目录的更深层，先核对上级目录。
    if not all(
        segment_patterns_overlap(left, right)
        for left, right in zip(parent_segments, recursive_segments)
    ):
        return False

    # 只有更深的第一级子目录本身能被单层通配符命中时才会重叠。
    first_level = recursive_segments[len(parent_segments)]
    parent_text = "/".join(parent_segments)
    candidate = f"{parent_text}/{first_level}" if parent_text else first_level
    return fnmatch.fnmatchcase(candidate, single)


def wildcard_patterns_overlap(first: str, second: str) -> bool:
    """判断两条通配符是否可能覆盖同一个文件。"""

    first_recursive = is_recursive_pattern(first)
    second_recursive = is_recursive_pattern(second)
    if not first_recursive and not second_recursive:
        return single_level_patterns_overlap(first, second)
    if first_recursive and second_recursive:
        if not prefixes_overlap(wildcard_prefix(first), wildcard_prefix(second)):
            return False
        return suffixes_overlap(extension_suffix(first), extension_suffix(second))
    if first_recursive:
        return single_level_vs_recursive_overlap(second, first)
    return single_level_vs_recursive_overlap(first, second)


def conflict_reason(first: str, second: str) -> str | None:
    """判断两条路径是否冲突，并给出原因。比较时不区分大小写。"""

    first_cf = first.casefold()
    second_cf = second.casefold()

    if first_cf == second_cf:
        return "路径完全相同"

    first_wild = has_wildcard(first_cf)
    second_wild = has_wildcard(second_cf)

    if first_wild and second_wild:
        if wildcard_patterns_overlap(first_cf, second_cf):
            return "通配符覆盖范围重叠"
        return None

    if first_wild or second_wild:
        pattern = first_cf if first_wild else second_cf
        path = second_cf if first_wild else first_cf
        if wildcard_covers_path(pattern, path):
            return "通配符范围覆盖了另一条路径"
        return None

    if first_cf.startswith(second_cf + "/") or second_cf.startswith(first_cf + "/"):
        return "父子目录或文件包含关系"

    return None


def analyze_text(text: str) -> Report:
    """检查 WAVES.md 文本，返回冲突和错误。"""

    report = Report()
    waves, errors = parse_waves(text)
    report.errors.extend(errors)

    if not waves:
        report.errors.append(
            "没有找到任何波次标题，请使用「## Wave 1」或「## 第 1 波」这样的格式。"
        )
        return report

    shared_paths = parse_shared_paths(text)

    for number in sorted(waves):
        wave = waves[number]
        for task in wave.tasks:
            if not task.has_write_line:
                report.errors.append(
                    f"第 {number} 波：任务「{task.title}」缺少「- 独占写入：」行，"
                    "无法确认写入边界。"
                )
            elif not task.declared_empty and not task.paths:
                report.errors.append(
                    f"第 {number} 波：任务「{task.title}」的「独占写入」没有解析出任何路径，"
                    "请明确写「无」或「只读」，或者列出具体路径。"
                )

        for left_index, left in enumerate(wave.tasks):
            for right in wave.tasks[left_index + 1 :]:
                seen_pairs: set[tuple[str, str]] = set()
                for left_path in left.paths:
                    for right_path in right.paths:
                        reason = conflict_reason(left_path, right_path)
                        if reason is None:
                            continue
                        pair = (left_path.casefold(), right_path.casefold())
                        if pair in seen_pairs:
                            continue
                        seen_pairs.add(pair)
                        report.conflicts.append(
                            f"第 {number} 波：任务「{left.title}」与「{right.title}」"
                            f"的独占写入范围冲突：`{left_path}` 与 `{right_path}`"
                            f"（{reason}）。"
                        )

        for task in wave.tasks:
            seen_shared: set[tuple[str, str]] = set()
            for task_path in task.paths:
                for shared_path in shared_paths:
                    reason = conflict_reason(task_path, shared_path)
                    if reason is None:
                        continue
                    pair = (task_path.casefold(), shared_path.casefold())
                    if pair in seen_shared:
                        continue
                    seen_shared.add(pair)
                    report.conflicts.append(
                        f"第 {number} 波：任务「{task.title}」的独占写入路径"
                        f"`{task_path}` 与共享文件清单里的 `{shared_path}` 冲突"
                        f"（{reason}）。共享文件交给第 {number} 波结束后的串行集成任务统一修改。"
                    )

    return report


def analyze_file(path: Path) -> Report:
    """读取文件并检查。"""

    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        report = Report()
        report.errors.append(f"读取文件失败：{path}（{exc}）")
        return report
    return analyze_text(text)


class ChineseArgumentParser(argparse.ArgumentParser):
    """参数错误时输出中文提示。"""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("add_help", False)
        super().__init__(*args, **kwargs)
        self.add_argument("-h", "--help", action="help", help="显示帮助并退出")

    def format_help(self) -> str:
        text = super().format_help()
        replacements = {
            "usage:": "用法：",
            "positional arguments:": "位置参数：",
            "options:": "选项：",
            "optional arguments:": "选项：",
            "show this help message and exit": "显示帮助并退出",
        }
        for old, new in replacements.items():
            text = text.replace(old, new)
        return text

    def print_usage(self, file=None) -> None:
        self._print_message(self.format_usage().replace("usage:", "用法："), file)

    def error(self, message: str) -> None:
        message = re.sub(
            r"the following arguments are required: (.+)",
            r"缺少必填参数：\1",
            message,
        )
        message = re.sub(
            r"unrecognized arguments: (.+)",
            r"无法识别的参数：\1",
            message,
        )
        self.print_usage(sys.stderr)
        sys.stderr.write(f"参数错误：{message}\n")
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = ChineseArgumentParser(
        description="检查同一个波次里各任务的独占写入范围是否冲突。",
    )
    parser.add_argument("waves", help="WAVES.md 文件路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    path = Path(args.waves)
    if not path.is_file():
        sys.stderr.write(f"参数错误：找不到 WAVES.md 文件：{path}\n")
        return 1

    report = analyze_file(path)
    for message in report.errors:
        sys.stdout.write(f"[失败] {message}\n")
    for message in report.conflicts:
        sys.stdout.write(f"[冲突] {message}\n")

    if report.failed:
        total = len(report.conflicts) + len(report.errors)
        sys.stdout.write(f"检查未通过，共发现 {total} 个问题。\n")
        return 1

    sys.stdout.write("检查通过：同一波次内没有发现写入范围冲突。\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
