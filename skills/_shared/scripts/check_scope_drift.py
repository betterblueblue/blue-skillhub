#!/usr/bin/env python3
"""检查 WAVES.md 是否又把 SPEC.md 里推迟或放弃的能力安排进了任务。"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path


SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")
# 单字「未」「免」会把「未来计划」「免费版」误当成否定，必须用完整否定词。
NEGATIVE_WORDS = re.compile(
    r"不做|不要做|不实现|不要实现|不支持|不包含|不含|不保留|不涉及"
    r"|推迟|放弃|暂不|暂不做|排除|严禁|禁止|无需|去掉|移除|砍掉"
    r"|未登录|免登录|未包含|未实现|未启用|未开放|未支持|免去|免除"
)
# 括号不当作分句符号，保证「不包含 C03（实时协作）」里的括号内容仍受否定保护。
CLAUSE_SPLIT_RE = re.compile(r"[,，。；;]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


@dataclass
class Capability:
    """能力取舍表里的一条记录。"""

    number: str
    name: str
    decision: str


@dataclass
class TaskSection:
    """WAVES.md 里的一个任务段落。"""

    title: str
    line_no: int
    body: list[tuple[int, str]]


@dataclass
class DriftFinding:
    """一处能力回流。"""

    task: str
    capability: Capability
    line_no: int
    excerpt: str
    matched_by: str


def clean_cell(value: str) -> str:
    """去掉单元格里的强调符号和反引号。"""

    cleaned = value.strip()
    cleaned = cleaned.replace("**", "").replace("__", "")
    return cleaned.replace("`", "").strip()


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


def column_index(header: list[str], keyword: str, fallback: int) -> int:
    """按表头关键字找列号。"""

    for index, cell in enumerate(header):
        if clean_cell(cell) == keyword:
            return index
    for index, cell in enumerate(header):
        if keyword in clean_cell(cell):
            return index
    return fallback


def capabilities_from_spec(path: Path) -> list[Capability]:
    """从 SPEC.md 的能力取舍表里取出推迟和放弃的能力。"""

    text = path.read_text(encoding="utf-8-sig")
    section = read_section(text, "能力取舍")
    if section is None:
        raise ValueError("SPEC.md 里没有找到「## 能力取舍」小节。")

    header, rows = parse_table(section)
    if not rows:
        raise ValueError("「## 能力取舍」下面没有读到表格内容。")

    number_index = column_index(header, "编号", 0)
    name_index = column_index(header, "能力", 1)
    decision_index = column_index(header, "决策", 2)
    required_index = max(number_index, name_index, decision_index)

    capabilities: list[Capability] = []
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        if required_index >= len(row):
            continue
        number = clean_cell(row[number_index])
        name = clean_cell(row[name_index])
        decision = clean_cell(row[decision_index])
        if not number or not name:
            continue
        if not (decision.startswith("推迟") or decision.startswith("放弃")):
            continue
        key = (number, name, decision)
        if key in seen:
            continue
        seen.add(key)
        capabilities.append(
            Capability(number=number, name=name, decision=decision)
        )

    return capabilities


def parse_tasks(text: str) -> list[TaskSection]:
    """按三级标题拆分 WAVES.md 的任务段落。"""

    tasks: list[TaskSection] = []
    current: TaskSection | None = None
    for index, line in enumerate(text.splitlines(), 1):
        if line.startswith("### "):
            title = line[4:].strip()
            current = TaskSection(title=title, line_no=index, body=[])
            tasks.append(current)
            continue
        if line.startswith("## "):
            current = None
            continue
        if current is not None:
            current.body.append((index, line))
    return tasks


def number_pattern(number: str) -> re.Pattern[str]:
    """构造能力编号的匹配规则，避免 C03 命中 C030。"""

    return re.compile(
        rf"(?<![0-9A-Za-z_]){re.escape(number)}(?![0-9A-Za-z_])",
        re.IGNORECASE,
    )


def name_is_checkable(name: str) -> bool:
    """能力名太短时容易误报，中文至少 2 个字，非中文至少 4 个字符。"""

    if not name:
        return False
    if CJK_RE.search(name):
        return len(name) >= 2
    return len(name) >= 4


def name_word_pattern(name: str) -> re.Pattern[str]:
    """非中文能力名按独立词匹配。"""

    return re.compile(
        rf"(?<![0-9A-Za-z_]){re.escape(name)}(?![0-9A-Za-z_])",
        re.IGNORECASE,
    )


def name_positions(clause: str, name: str) -> list[int]:
    """找出能力名在短句里出现的位置。"""

    if CJK_RE.search(name):
        lowered_clause = clause.casefold()
        lowered_name = name.casefold()
        positions: list[int] = []
        start = 0
        while True:
            index = lowered_clause.find(lowered_name, start)
            if index < 0:
                break
            positions.append(index)
            start = index + 1
        return positions

    return [match.start() for match in name_word_pattern(name).finditer(clause)]


def has_negation_before(clause: str, position: int) -> bool:
    """判断命中词前面（同一短句内）是否出现明确排除词。

    只要排除词从命中词之前开始就算生效，这样「未登录」这类完整否定词
    能保护它后面的「登录」，而「未来计划」里的「未」不会再被误当成否定。
    """

    return any(
        match.start() < position for match in NEGATIVE_WORDS.finditer(clause)
    )


def clause_has_positive_number(clause: str, pattern: re.Pattern[str]) -> bool:
    """短句里是否有不受前置否定保护的编号命中。"""

    for match in pattern.finditer(clause):
        if not has_negation_before(clause, match.start()):
            return True
    return False


def clause_has_positive_name(clause: str, name: str) -> bool:
    """短句里是否有不受前置否定保护的能力名命中。"""

    for position in name_positions(clause, name):
        if not has_negation_before(clause, position):
            return True
    return False


def find_drift(
    capabilities: list[Capability],
    tasks: list[TaskSection],
) -> list[DriftFinding]:
    """在任务标题和正文里查找已推迟或放弃的能力。"""

    findings: list[DriftFinding] = []
    patterns = [
        (capability, number_pattern(capability.number))
        for capability in capabilities
    ]

    for task in tasks:
        lines = [(task.line_no, task.title), *task.body]
        seen: set[tuple[int, str]] = set()
        for line_no, line in lines:
            if not line.strip():
                continue
            for clause in CLAUSE_SPLIT_RE.split(line):
                if not clause.strip():
                    continue
                for capability, pattern in patterns:
                    by_number = clause_has_positive_number(clause, pattern)
                    by_name = name_is_checkable(capability.name) and (
                        clause_has_positive_name(clause, capability.name)
                    )
                    if not by_number and not by_name:
                        continue
                    key = (line_no, capability.number)
                    if key in seen:
                        continue
                    seen.add(key)
                    if by_number and by_name:
                        matched_by = "能力编号和能力名"
                    elif by_number:
                        matched_by = "能力编号"
                    else:
                        matched_by = "能力名"
                    excerpt = line.strip().replace("\t", " ")
                    if len(excerpt) > 140:
                        excerpt = excerpt[:137] + "..."
                    findings.append(
                        DriftFinding(
                            task=task.title,
                            capability=capability,
                            line_no=line_no,
                            excerpt=excerpt,
                            matched_by=matched_by,
                        )
                    )

    return findings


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
        description="检查任务安排里是否重新出现了已推迟或放弃的能力。",
    )
    parser.add_argument("--spec", help="SPEC.md 文件路径")
    parser.add_argument("--waves", help="WAVES.md 文件路径")
    parser.add_argument("spec_arg", nargs="?", help="也可以按顺序直接传入 SPEC.md 路径")
    parser.add_argument("waves_arg", nargs="?", help="也可以按顺序直接传入 WAVES.md 路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    spec_value = args.spec or args.spec_arg
    waves_value = args.waves or args.waves_arg
    if not spec_value or not waves_value:
        parser.error("需要提供 --spec 和 --waves，或者按顺序传入 SPEC.md 和 WAVES.md。")

    spec_path = Path(spec_value)
    waves_path = Path(waves_value)
    for label, path in (("SPEC.md", spec_path), ("WAVES.md", waves_path)):
        if not path.is_file():
            sys.stderr.write(f"参数错误：找不到 {label} 文件：{path}\n")
            return 1

    try:
        capabilities = capabilities_from_spec(spec_path)
        waves_text = waves_path.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"读取文件失败：{exc}\n")
        return 1

    tasks = parse_tasks(waves_text)
    if not tasks:
        sys.stderr.write("检查未通过：WAVES.md 里没有读到任何任务段落。\n")
        return 1

    if not capabilities:
        sys.stdout.write(
            "检查通过：能力取舍表里没有推迟或放弃的能力，不需要检查回流。\n"
        )
        return 0

    findings = find_drift(capabilities, tasks)
    for finding in findings:
        capability = finding.capability
        sys.stdout.write(
            f"[回流] 任务「{finding.task}」第 {finding.line_no} 行"
            f"提到已{capability.decision}能力 {capability.number}"
            f"「{capability.name}」（按{finding.matched_by}命中）：{finding.excerpt}\n"
        )

    if findings:
        sys.stdout.write(f"检查未通过，共发现 {len(findings)} 处能力回流。\n")
        return 1

    sys.stdout.write(
        f"检查通过：{len(capabilities)} 个已推迟或放弃的能力都没有出现在任务里。\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
