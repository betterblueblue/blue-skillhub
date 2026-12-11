#!/usr/bin/env python3
"""扫描界面文件，检查是否还在使用 SPEC.md 术语表里的原始术语。

支持两种用法：从 SPEC.md 读取术语表，或者直接在命令行传入术语。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path


UI_EXTENSIONS = {".vue", ".html", ".jsx", ".tsx", ".svelte", ".wxml"}
EXTRA_SCANNED_FILE_NAMES = {"pages.json", "manifest.json"}
MENU_DIR_SEGMENTS = {
    "router",
    "routes",
    "menu",
    "menus",
    "locale",
    "locales",
    "i18n",
    "lang",
    "constants",
    "schemas",
    "schema",
    "columns",
    "hooks",
    "stores",
    "store",
    "messages",
    "labels",
    "copy",
    "config",
    "components",
    "pages",
    "views",
}
MENU_FILE_EXTENSIONS = {".ts", ".js", ".json"}
# 目录名之外，常见的列定义、表单结构、提示文案文件也按文件名纳入扫描。
MENU_FILE_STEMS = {
    "columns",
    "schema",
    "schemas",
    "messages",
    "labels",
    "constants",
    "routes",
    "router",
    "menu",
    "menus",
}
TEST_DIR_NAMES = {"tests", "__tests__"}
TEST_FILE_RE = re.compile(r"\.(?:test|spec)\.[^./]+$")
SKIPPED_DIR_NAMES = {
    "node_modules",
    "dist",
    "build",
    "unpackage",
    ".git",
    ".v2",
    "intent-chain",
}
MAX_DISPLAYED_HITS = 20
TERM_SPLIT_RE = re.compile(r"[,，、;；\n]+")
SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")
EMPTY_TERM_MARKERS = {"无", "无术语", "暂无", "不适用", "n/a"}
MATERIAL_LINE_KEYWORDS = ("素材目录", "素材路径")

BLOCK_COMMENT_RE = re.compile(r"<!--.*?-->|/\*.*?\*/", re.DOTALL)
LINE_COMMENT_RE = re.compile(r"(?<![:'\"A-Za-z0-9_])//.*$")


@dataclass
class Hit:
    """一处术语命中。"""

    relative_path: str
    line_no: int
    term: str
    excerpt: str


def clean_cell(value: str) -> str:
    """去掉表格单元格里的强调符号和反引号。"""

    cleaned = value.strip()
    cleaned = cleaned.replace("**", "").replace("__", "")
    cleaned = cleaned.replace("`", "").strip()
    return cleaned


def split_table_row(line: str) -> list[str]:
    """按竖线拆分表格行，不拆反引号里面的竖线。"""

    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]

    cells: list[str] = []
    buffer: list[str] = []
    in_code = False
    for char in text:
        if char == "`":
            in_code = not in_code
            buffer.append(char)
        elif char == "|" and not in_code:
            cells.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    cells.append("".join(buffer).strip())
    return cells


def is_separator_row(cells: list[str]) -> bool:
    """判断是不是 Markdown 表格的分隔行。"""

    if not cells:
        return False
    return all(SEPARATOR_CELL_RE.match(cell.replace(" ", "")) for cell in cells)


def parse_table(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    """解析 Markdown 表格，返回表头和内容行。"""

    header: list[str] = []
    rows: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            continue
        cells = split_table_row(stripped)
        if is_separator_row(cells):
            continue
        if not header:
            header = cells
            continue
        rows.append(cells)
    return header, rows


def read_section(text: str, heading: str) -> list[str] | None:
    """读取指定二级标题下的小节内容。"""

    lines = text.splitlines()
    start: int | None = None
    for index, line in enumerate(lines):
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match and match.group(1).strip().startswith(heading):
            start = index + 1
            break

    if start is None:
        return None

    section: list[str] = []
    for line in lines[start:]:
        if re.match(r"^##\s+", line):
            break
        section.append(line)
    return section


def terms_from_spec(path: Path) -> tuple[list[str], list[str]]:
    """从 SPEC.md 读取原始术语和素材目录。"""

    text = path.read_text(encoding="utf-8-sig")
    section = read_section(text, "术语表")
    if section is None:
        raise ValueError("SPEC.md 里没有找到「## 术语表」小节。")

    header, rows = parse_table(section)
    section_text = "\n".join(section)
    if not rows:
        if any(marker in section_text for marker in ("无术语", "不适用", "无")):
            return [], material_paths_from_spec(text)
        raise ValueError("「## 术语表」下面没有读到表格内容。")

    term_index = 0
    for index, cell in enumerate(header):
        if "原始术语" in clean_cell(cell):
            term_index = index
            break

    terms: list[str] = []
    for row in rows:
        if term_index >= len(row):
            continue
        term = clean_cell(row[term_index])
        if (
            not term
            or "{" in term
            or "}" in term
            or term in {"原始术语", "术语", "-", "—"}
            or term.casefold() in EMPTY_TERM_MARKERS
        ):
            continue
        if term not in terms:
            terms.append(term)

    return terms, material_paths_from_spec(text)


def material_paths_from_spec(text: str) -> list[str]:
    """只读取设计与视觉基线里明确写着素材目录或素材路径的行。"""

    section = read_section(text, "设计与视觉基线")
    if section is None:
        return []

    paths: list[str] = []
    for line in section:
        if not any(keyword in line for keyword in MATERIAL_LINE_KEYWORDS):
            continue
        for value in re.findall(r"`([^`]+)`", line):
            path = normalize_relative_path(value)
            if path and path not in paths:
                paths.append(path)
    return paths


def source_hits_from_spec(text: str, terms: list[str]) -> list[str]:
    """检查能力取舍表的能力列是否直接使用了原始术语。"""

    if not terms:
        return []
    section = read_section(text, "能力取舍")
    if section is None:
        return []

    header, rows = parse_table(section)
    if not rows:
        return []

    name_index = 1
    number_index = 0
    for index, cell in enumerate(header):
        if "编号" in clean_cell(cell):
            number_index = index
            break
    for index, cell in enumerate(header):
        if "能力" in clean_cell(cell):
            name_index = index
            break

    messages: list[str] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if name_index >= len(row):
            continue
        cell = clean_cell(row[name_index])
        if not cell:
            continue
        number = (
            clean_cell(row[number_index])
            if number_index < len(row)
            else ""
        )
        label = f"{number} {cell}".strip() if number else cell
        lowered = cell.casefold()
        for term in terms:
            if not term or term.casefold() not in lowered:
                continue
            key = (label, term)
            if key in seen:
                continue
            seen.add(key)
            messages.append(
                f"[源头命中] SPEC.md 能力取舍「{label}」出现原始术语「{term}」"
            )
    return messages


def normalize_relative_path(value: str) -> str:
    """统一路径写法，方便比较。"""

    path = value.strip().strip("`").replace("\\", "/")
    path = re.sub(r"/+", "/", path)
    while path.startswith("./"):
        path = path[2:]
    return path.strip("/")


def parse_term_arguments(values: list[str]) -> list[str]:
    """拆分命令行传入的术语。"""

    terms: list[str] = []
    for value in values:
        for part in TERM_SPLIT_RE.split(value):
            term = clean_cell(part)
            if term and term not in terms:
                terms.append(term)
    return terms


def parse_exclude_arguments(values: list[str]) -> list[str]:
    """拆分命令行传入的排除目录。"""

    entries: list[str] = []
    for value in values:
        for part in TERM_SPLIT_RE.split(value):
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


def is_scanned_file(relative_path: str) -> bool:
    """判断这个文件是否属于要扫描的界面文案范围。"""

    parts = relative_path.replace("\\", "/").split("/")
    name = parts[-1]
    lowered_name = name.casefold()
    suffix = Path(lowered_name).suffix

    # 测试目录和测试文件里常放示例文案，扫进来只会制造误报。
    if any(part.casefold() in TEST_DIR_NAMES for part in parts[:-1]):
        return False
    if TEST_FILE_RE.search(lowered_name):
        return False

    if suffix in UI_EXTENSIONS:
        return True
    if lowered_name in EXTRA_SCANNED_FILE_NAMES:
        return True
    if suffix in MENU_FILE_EXTENSIONS:
        if any(part.casefold() in MENU_DIR_SEGMENTS for part in parts[:-1]):
            return True
        stem = lowered_name[: -len(suffix)] if suffix else lowered_name
        return any(
            stem == word or stem.endswith(word) for word in MENU_FILE_STEMS
        )
    return False


def strip_comments(text: str) -> str:
    """把注释内容换成空格，保留原来的行数。"""

    def mask_comment(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return BLOCK_COMMENT_RE.sub(mask_comment, text)


def strip_inline_comment(line: str) -> str:
    """去掉行尾的 // 注释，但保留网址里的 //。"""

    return LINE_COMMENT_RE.sub("", line)


def scan_text(
    text: str,
    terms: list[str],
    relative_path: str = "input.txt",
) -> list[Hit]:
    """检查一段文本里的原始术语，注释内容会先被去掉。"""

    hits: list[Hit] = []
    cleaned_text = strip_comments(text)
    for line_no, line in enumerate(cleaned_text.splitlines(), 1):
        line = strip_inline_comment(line)
        if not line.strip():
            continue
        lowered = line.casefold()
        for term in terms:
            if term and term.casefold() in lowered:
                excerpt = line.strip().replace("\t", " ")
                if len(excerpt) > 140:
                    excerpt = excerpt[:137] + "..."
                hits.append(
                    Hit(
                        relative_path=relative_path,
                        line_no=line_no,
                        term=term,
                        excerpt=excerpt,
                    )
                )
    return hits


def scan_project(
    root: Path,
    terms: list[str],
    excluded_paths: list[str] | None = None,
) -> tuple[list[Hit], list[str], int]:
    """扫描项目里的界面文案文件，返回命中、读文件错误和扫描文件数。"""

    excluded_paths = excluded_paths or []
    excluded_names = {entry.casefold() for entry in excluded_paths if "/" not in entry}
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

            file_path = current / name
            try:
                text = file_path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError as exc:
                errors.append(f"读取文件失败：{relative}（{exc}）")
                continue

            scanned += 1
            hits.extend(scan_text(text, terms, relative))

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
        description="扫描界面文件，检查是否还在使用原始术语。",
    )
    parser.add_argument("--spec", help="SPEC.md 文件路径，从术语表读取术语")
    parser.add_argument("--root", required=True, help="要扫描的项目根目录")
    parser.add_argument(
        "--terms",
        help="直接传入原始术语，多个术语用逗号或顿号分隔",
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

    if not args.spec and args.terms is None:
        sys.stderr.write("参数错误：需要提供 --spec 或 --terms 其中一个。\n")
        return 1

    material_paths: list[str] = []
    source_findings: list[str] = []
    if args.spec:
        spec_path = Path(args.spec)
        if not spec_path.is_file():
            sys.stderr.write(f"参数错误：找不到 SPEC.md 文件：{spec_path}\n")
            return 1
        try:
            spec_text = spec_path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            sys.stderr.write(f"读取文件失败：{spec_path}（{exc}）\n")
            return 1

        if args.terms is not None:
            terms = parse_term_arguments([args.terms])
            material_paths = material_paths_from_spec(spec_text)
            if not terms:
                sys.stderr.write("参数错误：--terms 里没有读到有效术语。\n")
                return 1
        else:
            try:
                terms, material_paths = terms_from_spec(spec_path)
            except (OSError, ValueError) as exc:
                sys.stderr.write(f"读取术语表失败：{exc}\n")
                return 1

        source_findings = source_hits_from_spec(spec_text, terms)
    else:
        terms = parse_term_arguments([args.terms])
        if not terms:
            sys.stderr.write("参数错误：--terms 里没有读到有效术语。\n")
            return 1

    for message in source_findings:
        sys.stdout.write(message + "\n")

    if not terms:
        if source_findings:
            sys.stdout.write("检查未通过：SPEC.md 能力取舍表里直接使用了原始术语。\n")
            return 1
        sys.stdout.write("检查通过：术语表里没有需要扫描的原始术语。\n")
        return 0

    extra_excludes = parse_exclude_arguments(args.exclude)
    excluded_paths = material_paths + [
        entry for entry in extra_excludes if entry not in material_paths
    ]

    hits, errors, scanned = scan_project(root, terms, excluded_paths)
    for message in errors:
        sys.stderr.write(f"[失败] {message}\n")

    for hit in hits[:MAX_DISPLAYED_HITS]:
        sys.stdout.write(
            f"[命中] {hit.relative_path}:{hit.line_no} "
            f"命中「{hit.term}」：{hit.excerpt}\n"
        )
    if len(hits) > MAX_DISPLAYED_HITS:
        sys.stdout.write(
            f"另有 {len(hits) - MAX_DISPLAYED_HITS} 处命中没有展示。\n"
        )

    if hits or errors or source_findings:
        if hits:
            sys.stdout.write(
                f"检查未通过：扫描 {scanned} 个界面文件，"
                f"发现 {len(hits)} 处原始术语。\n"
            )
        if errors:
            sys.stderr.write(
                f"检查未通过：有 {len(errors)} 个文件读取失败。\n"
            )
        if source_findings:
            sys.stdout.write(
                f"检查未通过：SPEC.md 能力取舍表里有 {len(source_findings)} 处"
                "直接使用了原始术语。\n"
            )
        return 1

    if scanned == 0:
        sys.stdout.write("检查通过：没有找到需要扫描的界面文件。\n")
    else:
        sys.stdout.write(
            f"检查通过：扫描 {scanned} 个界面文件，没有发现原始术语。\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
