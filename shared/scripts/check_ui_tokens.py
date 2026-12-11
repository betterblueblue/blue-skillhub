#!/usr/bin/env python3
"""扫描前端业务文件，检查硬编码的彩色色值和廉价的紫蓝渐变。

这是一个轻量的视觉底线检查，只依赖标准库：
1. 业务文件里不应该直接写彩色的十六进制色值，颜色应该来自主题变量。
2. 不应该使用默认的紫到蓝渐变，这种搭配很容易显得廉价。

主题定义文件（theme、tokens、variables 等）允许写具体色值。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path


UI_EXTENSIONS = {
    ".vue",
    ".jsx",
    ".tsx",
    ".svelte",
    ".html",
    ".wxml",
    ".css",
    ".scss",
    ".less",
}
# 这些是标记类文件，标签之间的纯文本不是样式，需要单独判断。
MARKUP_EXTENSIONS = {
    ".vue",
    ".jsx",
    ".tsx",
    ".svelte",
    ".html",
    ".wxml",
}
SKIPPED_DIR_NAMES = {
    "node_modules",
    "dist",
    "build",
    "unpackage",
    ".git",
    ".v2",
    "intent-chain",
    "tests",
    "__tests__",
}
# 文件名里出现这些词时，视为主题或样式变量的定义文件。
THEME_FILE_KEYWORDS = (
    "theme",
    "token",
    "tokens",
    "variables",
    "vars",
    "tailwind.config",
    "ui-preview",
)
MAX_DISPLAYED_HITS = 20

BLOCK_COMMENT_RE = re.compile(r"<!--.*?-->|/\*.*?\*/", re.DOTALL)
LINE_COMMENT_RE = re.compile(r"(?<![:'\"A-Za-z0-9_])//.*$")
HEX_RE = re.compile(
    r"(?<![A-Za-z0-9_&])"
    r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})"
    r"(?![0-9a-fA-F])"
)
TEST_FILE_RE = re.compile(r"\.(?:test|spec)\.[^./]+$")
# href="#abc"、url(#gradient) 这类锚点不是颜色，检查前先去掉。
ANCHOR_PATTERNS = (
    re.compile(
        r"""(?:href|src|action|to|xlink:href)\s*=\s*["']#[^"']*["']""",
        re.IGNORECASE,
    ),
    re.compile(r"url\(\s*#[^)]*\)", re.IGNORECASE),
)
# Tailwind 的渐变色分三个互不重叠的色系，只有跨系组合才算廉价紫蓝渐变。
# 紫系和蓝系各自内部同系渐变，例如 from-purple-500 to-purple-700，直接放行。
TAILWIND_COLOR_FAMILIES = {
    "purple": "purple",
    "violet": "purple",
    "fuchsia": "purple",
    "blue": "blue",
    "cyan": "blue",
    "sky": "blue",
    "indigo": "indigo",
}
TAILWIND_GRADIENT_COLOR_RE = re.compile(
    r"\b(from|to)-([a-z]+)-", re.IGNORECASE
)
LINEAR_GRADIENT_START_RE = re.compile(r"linear-gradient\(", re.IGNORECASE)
RGB_FUNCTION_RE = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})",
    re.IGNORECASE,
)
PURPLE_KEYWORD_RE = re.compile(r"purple|violet|indigo|fuchsia|magenta", re.IGNORECASE)
BLUE_KEYWORD_RE = re.compile(r"\bblue\b|\bcyan\b|\bsky\b|\bazure\b", re.IGNORECASE)
# 常见的紫蓝渐变配色，出现这两种颜色组合时提示。
PURPLE_HEX = {
    "8b5cf6",
    "a855f7",
    "7c3aed",
    "9333ea",
    "6366f1",
    "4f46e5",
    "8e44ad",
    "9b59b6",
}
BLUE_HEX = {
    "3b82f6",
    "2563eb",
    "1d4ed8",
    "0ea5e9",
    "06b6d4",
    "60a5fa",
    "3498db",
    "2196f3",
    "2b6cb0",
}
ARGUMENT_SPLIT_RE = re.compile(r"[,，、;；]+")
# style 和 script 块里的内容是代码或样式，不能当成 HTML 纯文本。
RAW_TEXT_CLOSE_RES = {
    "style": re.compile(r"</style\s*>", re.IGNORECASE),
    "script": re.compile(r"</script\s*>", re.IGNORECASE),
}
TAG_NAME_RE = re.compile(r"\s*(/?)\s*([A-Za-z][\w:.-]*)")
TAG_OPEN_RE = re.compile(r"/?[A-Za-z][\w:.-]*")


@dataclass
class Hit:
    """一处视觉底线问题。"""

    relative_path: str
    line_no: int
    reason: str
    excerpt: str


def normalize_relative_path(value: str) -> str:
    """统一路径写法，方便比较。"""

    path = value.strip().strip("`").replace("\\", "/")
    path = re.sub(r"/+", "/", path)
    while path.startswith("./"):
        path = path[2:]
    return path.strip("/")


def parse_arguments(values: list[str]) -> list[str]:
    """拆分可以传多次、也可以用逗号分隔的参数。"""

    entries: list[str] = []
    for value in values:
        for part in ARGUMENT_SPLIT_RE.split(value):
            entry = normalize_relative_path(part)
            if entry and entry not in entries:
                entries.append(entry)
    return entries


def path_is_under(relative_path: str, entry: str) -> bool:
    """判断相对路径是否等于某个目录或位于它下面。"""

    path = relative_path.replace("\\", "/").casefold().strip("/")
    target = entry.replace("\\", "/").casefold().strip("/")
    if not target:
        return False
    return path == target or path.startswith(target + "/")


def directory_is_excluded(
    name: str,
    relative_path: str,
    excluded_names: set[str],
    excluded_paths: list[str],
) -> bool:
    """判断目录是否应该跳过。"""

    lowered = name.casefold()
    if lowered in SKIPPED_DIR_NAMES or lowered in excluded_names:
        return True
    for entry in excluded_paths:
        if path_is_under(relative_path, entry):
            return True
        if "/" not in entry and lowered == entry.casefold():
            return True
    return False


def file_is_excluded(
    relative_path: str,
    excluded_paths: list[str],
) -> bool:
    """判断文件是否落在排除范围里。"""

    for entry in excluded_paths:
        if path_is_under(relative_path, entry):
            return True
        if "/" not in entry and entry.casefold() in {
            part.casefold() for part in relative_path.split("/")[:-1]
        }:
            return True
    return False


def is_theme_file(relative_path: str) -> bool:
    """判断是不是允许写具体色值的主题定义文件。"""

    name = relative_path.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return any(keyword in name for keyword in THEME_FILE_KEYWORDS)


def is_scanned_file(relative_path: str) -> bool:
    """判断这个文件是否属于要扫描的前端业务文件。"""

    parts = relative_path.replace("\\", "/").split("/")
    lowered_name = parts[-1].casefold()
    suffix = Path(lowered_name).suffix

    if suffix not in UI_EXTENSIONS:
        return False
    if TEST_FILE_RE.search(lowered_name):
        return False
    return not is_theme_file(relative_path)


def file_is_allowed(relative_path: str, allowed_files: list[str]) -> bool:
    """判断文件是否在允许写色值的名单里。"""

    relative = relative_path.replace("\\", "/").casefold()
    name = relative.rsplit("/", 1)[-1]
    for entry in allowed_files:
        target = entry.casefold()
        if target.endswith("/"):
            if relative.startswith(target):
                return True
            continue
        if "/" not in target:
            if name == target:
                return True
            continue
        if relative == target:
            return True
    return False


def strip_comments(text: str) -> str:
    """把注释内容换成空格，保留原来的行数。"""

    def mask_comment(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return BLOCK_COMMENT_RE.sub(mask_comment, text)


def strip_inline_comment(line: str) -> str:
    """去掉行尾的 // 注释，但保留网址里的 //。"""

    return LINE_COMMENT_RE.sub("", line)


def strip_anchor_fragments(line: str) -> str:
    """去掉 href、url() 里的锚点片段。"""

    for pattern in ANCHOR_PATTERNS:
        line = pattern.sub(" ", line)
    return line


def is_neutral_hex(hex_str: str) -> bool:
    """判断十六进制色值是不是纯黑、纯白或灰阶。

    支持 3 位、6 位和 8 位写法；8 位写法最后两位是透明度，不参与判断。
    R、G、B 三个通道相等就说明没有色相，归入灰阶。
    """

    value = hex_str.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    elif len(value) == 8:
        value = value[:6]
    elif len(value) != 6:
        return False
    try:
        red = int(value[0:2], 16)
        green = int(value[2:4], 16)
        blue = int(value[4:6], 16)
    except ValueError:
        return False
    return red == green == blue


def is_markup_path(relative_path: str) -> bool:
    """判断文件是不是标记类模板，模板里的纯文本要区别对待。"""

    suffix = Path(relative_path.replace("\\", "/").lower()).suffix
    return suffix in MARKUP_EXTENSIONS


def looks_like_tag(tag_text: str) -> bool:
    """判断尖括号里的内容是不是标签，排除代码里的比较表达式。"""

    stripped = tag_text.strip()
    if not stripped:
        return False
    if stripped.startswith("!"):
        # <!DOCTYPE html> 这类声明。
        return True
    if tag_text[:1].isspace():
        # a < b 这种比较表达式，尖括号后面会跟着空格。
        return False
    if "&&" in stripped or "||" in stripped:
        return False
    return TAG_OPEN_RE.match(stripped) is not None


def markup_text_ranges(
    line: str,
    state: dict[str, str | bool],
) -> list[tuple[int, int]]:
    """找出一行里属于标签之间纯文本的区间。

    state 需要跨行保存：raw_tag 记录当前是否在 style、script 块里，
    in_text 记录行首是否已经处在两个标签之间的文本位置。
    标签属性、style 和 script 块里的内容都不算纯文本。
    """

    ranges: list[tuple[int, int]] = []
    length = len(line)
    index = 0
    in_text = bool(state["in_text"])

    while index < length:
        raw_tag = str(state["raw_tag"])
        if raw_tag:
            close = RAW_TEXT_CLOSE_RES[raw_tag].search(line, index)
            if close is None:
                state["in_text"] = False
                return ranges
            # 结束标签之后继续按普通标签解析。
            state["raw_tag"] = ""
            index = close.start()
            in_text = True

        tag_start = line.find("<", index)
        if tag_start < 0:
            if in_text:
                ranges.append((index, length))
            state["in_text"] = in_text
            return ranges
        if tag_start > index and in_text:
            ranges.append((index, tag_start))

        tag_end = line.find(">", tag_start + 1)
        if tag_end < 0:
            # 标签跨行时，本行剩下的内容都是属性。
            state["in_text"] = False
            return ranges

        tag_text = line[tag_start + 1 : tag_end]
        if not looks_like_tag(tag_text):
            # 不是标签，只是代码里的比较符号，跳过这个尖括号继续看。
            index = tag_start + 1
            continue

        tag_match = TAG_NAME_RE.match(tag_text)
        if tag_match and not tag_match.group(1):
            tag_name = tag_match.group(2).casefold()
            if tag_name in RAW_TEXT_CLOSE_RES:
                state["raw_tag"] = tag_name

        index = tag_end + 1
        in_text = True

    state["in_text"] = in_text
    return ranges


def position_is_text_node(position: int, ranges: list[tuple[int, int]]) -> bool:
    """判断某个位置是否落在纯文本区间里。"""

    return any(start <= position < end for start, end in ranges)


def tailwind_gradient_families(line: str) -> tuple[set[str], set[str]]:
    """分别取出 from- 和 to- 颜色所属的色系。"""

    from_families: set[str] = set()
    to_families: set[str] = set()
    for match in TAILWIND_GRADIENT_COLOR_RE.finditer(line):
        family = TAILWIND_COLOR_FAMILIES.get(match.group(2).casefold())
        if family is None:
            continue
        if match.group(1).casefold() == "from":
            from_families.add(family)
        else:
            to_families.add(family)
    return from_families, to_families


def linear_gradient_arguments(text: str) -> list[str]:
    """按括号配对取出每个 linear-gradient 的完整参数内容。

    rgba() 这类颜色函数里还有一层括号，不能简单地用 [^()]* 截断。
    """

    arguments: list[str] = []
    for match in LINEAR_GRADIENT_START_RE.finditer(text):
        depth = 1
        index = match.end()
        while index < len(text) and depth > 0:
            char = text[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            index += 1
        if depth == 0:
            arguments.append(text[match.end() : index - 1])
    return arguments


def rgb_looks_purple(red: int, green: int, blue: int) -> bool:
    """判断一个 rgb 数值是否落在紫色系。"""

    return blue >= 160 and red >= 80 and red > green + 20 and blue >= green + 50


def rgb_looks_blue(red: int, green: int, blue: int) -> bool:
    """判断一个 rgb 数值是否落在蓝色系。"""

    return blue >= 160 and red <= 105 and blue > red + 40


def gradient_families(arguments: str) -> set[str]:
    """判断一段渐变参数里出现过的色系。"""

    families: set[str] = set()
    if PURPLE_KEYWORD_RE.search(arguments):
        families.add("purple")
    if BLUE_KEYWORD_RE.search(arguments):
        families.add("blue")

    values = {
        match.group(0)[1:].casefold() for match in HEX_RE.finditer(arguments)
    }
    if values & PURPLE_HEX:
        families.add("purple")
    if values & BLUE_HEX:
        families.add("blue")

    for match in RGB_FUNCTION_RE.finditer(arguments):
        red, green, blue = (int(match.group(index)) for index in (1, 2, 3))
        if rgb_looks_purple(red, green, blue):
            families.add("purple")
        if rgb_looks_blue(red, green, blue):
            families.add("blue")
    return families


def has_cheap_gradient(line: str) -> bool:
    """判断一行里是否出现了廉价的紫蓝渐变。"""

    from_families, to_families = tailwind_gradient_families(line)
    if any(
        left != right for left in from_families for right in to_families
    ):
        return True

    for arguments in linear_gradient_arguments(line):
        families = gradient_families(arguments)
        if "purple" in families and "blue" in families:
            return True
    return False


def scan_text(
    text: str,
    relative_path: str = "input.txt",
) -> list[Hit]:
    """检查一段前端代码里的硬编码色值和紫蓝渐变。"""

    hits: list[Hit] = []
    cleaned_text = strip_comments(text)
    markup = is_markup_path(relative_path)
    markup_state: dict[str, str | bool] = {"raw_tag": "", "in_text": False}

    # 用换行切分并手动记录行号，模板状态才能跨行延续。
    for line_no, line in enumerate(cleaned_text.split("\n"), 1):
        line = strip_inline_comment(line)
        if not line.strip():
            # 空行不改变 style、script 块和文本节点的跨行状态。
            continue
        line = strip_anchor_fragments(line)
        text_ranges = markup_text_ranges(line, markup_state) if markup else []

        excerpt = line.strip().replace("\t", " ")
        if len(excerpt) > 140:
            excerpt = excerpt[:137] + "..."

        if has_cheap_gradient(line):
            hits.append(
                Hit(
                    relative_path=relative_path,
                    line_no=line_no,
                    reason="使用了廉价默认的紫蓝渐变",
                    excerpt=excerpt,
                )
            )

        for match in HEX_RE.finditer(line):
            if is_neutral_hex(match.group(0)):
                continue
            if markup and position_is_text_node(match.start(), text_ranges):
                # 模板里的 #001、#102400 是纯文本编号，不是色值。
                continue
            hits.append(
                Hit(
                    relative_path=relative_path,
                    line_no=line_no,
                    reason=f"硬编码了彩色十六进制色值 {match.group(0)}",
                    excerpt=excerpt,
                )
            )
    return hits


def scan_project(
    root: Path,
    allowed_files: list[str] | None = None,
    excluded_paths: list[str] | None = None,
) -> tuple[list[Hit], list[str], int]:
    """扫描项目里的前端业务文件，返回命中、读文件错误和扫描文件数。"""

    allowed_files = allowed_files or []
    excluded_paths = excluded_paths or []
    excluded_names = {
        entry.casefold() for entry in excluded_paths if "/" not in entry
    }
    hits: list[Hit] = []
    errors: list[str] = []
    scanned = 0

    for dir_path, dir_names, file_names in os.walk(root):
        current = Path(dir_path)
        try:
            relative_dir = current.relative_to(root).as_posix()
        except ValueError:
            relative_dir = ""
        if relative_dir == ".":
            relative_dir = ""

        kept_dirs: list[str] = []
        for name in sorted(dir_names):
            relative = f"{relative_dir}/{name}" if relative_dir else name
            if directory_is_excluded(name, relative, excluded_names, excluded_paths):
                continue
            kept_dirs.append(name)
        dir_names[:] = kept_dirs

        for name in sorted(file_names):
            relative = f"{relative_dir}/{name}" if relative_dir else name
            if not is_scanned_file(relative):
                continue
            if file_is_excluded(relative, excluded_paths):
                continue
            if file_is_allowed(relative, allowed_files):
                continue

            file_path = current / name
            try:
                text = file_path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError as exc:
                errors.append(f"读取文件失败：{relative}（{exc}）")
                continue

            scanned += 1
            hits.extend(scan_text(text, relative))

    return hits, errors, scanned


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
        description="扫描前端业务文件，检查硬编码彩色色值和廉价的紫蓝渐变。",
    )
    parser.add_argument("--root", required=True, help="要扫描的项目根目录")
    parser.add_argument(
        "--allow-file",
        action="append",
        default=[],
        help="允许写具体色值的文件路径或文件名，可以传多次",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="额外排除的目录，可以传多次或用逗号分隔",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    root = Path(args.root)
    if not root.is_dir():
        sys.stderr.write(f"参数错误：项目根目录不存在或不是目录：{root}\n")
        return 1

    allowed_files = parse_arguments(args.allow_file)
    excluded_paths = parse_arguments(args.exclude)

    hits, errors, scanned = scan_project(root, allowed_files, excluded_paths)
    for message in errors:
        sys.stderr.write(f"[失败] {message}\n")

    for hit in hits[:MAX_DISPLAYED_HITS]:
        sys.stdout.write(
            f"[违规] {hit.relative_path}:{hit.line_no} "
            f"{hit.reason}：{hit.excerpt}\n"
        )
    if len(hits) > MAX_DISPLAYED_HITS:
        sys.stdout.write(
            f"另有 {len(hits) - MAX_DISPLAYED_HITS} 处违规没有展示。\n"
        )

    if hits or errors:
        if hits:
            sys.stdout.write(
                f"检查未通过：扫描 {scanned} 个前端文件，"
                f"发现 {len(hits)} 处视觉底线问题。\n"
            )
        if errors:
            sys.stderr.write(f"检查未通过：有 {len(errors)} 个文件读取失败。\n")
        return 1

    if scanned == 0:
        sys.stdout.write("检查通过：没有找到需要扫描的前端文件。\n")
    else:
        sys.stdout.write(
            f"检查通过：扫描 {scanned} 个前端文件，"
            "没有发现硬编码彩色色值或紫蓝渐变。\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
