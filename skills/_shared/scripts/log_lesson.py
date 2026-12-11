#!/usr/bin/env python3
"""记录和查看本机错题本（JSONL 账本）。

账本默认放在 ~/.blue-skillhub/evolution-inbox.jsonl。
可以用环境变量 BLUE_SKILLHUB_INBOX 或全局参数 --file 换成别的文件，
其中 --file 的优先级最高。

子命令：
    add      新增一条错题，默认会把重复的未处理错题合并
    list     按状态和档位列出错题
    mark     更新一条错题的状态
    summary  统计各状态的条数，并按档位和技能分组
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


VALID_TIERS = ("script", "skill", "shared", "project")
VALID_STATUSES = ("open", "applied", "rejected", "project_only")
VALID_STATUS_FILTERS = (*VALID_STATUSES, "all")

ENV_INBOX = "BLUE_SKILLHUB_INBOX"
DEFAULT_INBOX_DIR = ".blue-skillhub"
DEFAULT_INBOX_FILE = "evolution-inbox.jsonl"

MAX_SKILL_LENGTH = 120
MAX_MISTAKE_LENGTH = 300
MAX_CORRECTION_LENGTH = 300
MAX_PROJECT_LENGTH = 80
MAX_EVIDENCE_LENGTH = 160
MAX_RESOLUTION_LENGTH = 300


class ValidationError(ValueError):
    """输入内容不符合要求。"""


class LedgerError(Exception):
    """账本读写出错。"""


@dataclass
class Ledger:
    """内存里的账本内容。"""

    records: list[dict[str, Any]] = field(default_factory=list)
    # 读不懂的行先原样留着，改写账本时放回文件末尾，避免丢数据。
    broken_lines: list[str] = field(default_factory=list)


def now_local() -> datetime:
    """当前本地时间，带时区信息。"""

    return datetime.now().astimezone()


def format_moment(moment: datetime) -> str:
    """把时间写成精确到秒的 ISO 8601 文本。"""

    return moment.isoformat(timespec="seconds")


def collapse_whitespace(value: Any) -> str:
    """去掉首尾空白，并把中间的连续空白（含换行）合成一个空格。"""

    if value is None:
        return ""
    return " ".join(str(value).split())


def safe_text(value: Any) -> str:
    """把字段转成用于显示的文本，缺失时返回空串。"""

    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def record_status(record: dict[str, Any]) -> str:
    """读取记录状态；缺失或无法识别的状态按 open 处理。"""

    status = record.get("status")
    if isinstance(status, str) and status in VALID_STATUSES:
        return status
    return "open"


def record_count(record: dict[str, Any]) -> int:
    """读取累计出现次数，异常值按 1 处理。"""

    try:
        count = int(record.get("count", 1))
    except (TypeError, ValueError):
        return 1
    return count if count > 0 else 1


def check_required_text(flag: str, value: str, max_length: int) -> str:
    """检查必填文本，返回去掉多余空白后的内容。"""

    text = collapse_whitespace(value)
    if not text:
        raise ValidationError(f"{flag} 不能为空。")
    if len(text) > max_length:
        raise ValidationError(
            f"{flag} 最多 {max_length} 个字符（当前 {len(text)} 个）。"
        )
    return text


def check_optional_text(flag: str, value: str | None, max_length: int) -> str:
    """检查可选文本，返回去掉多余空白后的内容。"""

    text = collapse_whitespace(value)
    if len(text) > max_length:
        raise ValidationError(
            f"{flag} 最多 {max_length} 个字符（当前 {len(text)} 个）。"
        )
    return text


def resolve_inbox_path(cli_value: str | None) -> Path:
    """按优先级选账本路径：--file > 环境变量 > 默认位置。"""

    if cli_value and cli_value.strip():
        return Path(cli_value).expanduser()
    env_value = os.environ.get(ENV_INBOX, "").strip()
    if env_value:
        return Path(env_value).expanduser()
    return Path.home() / DEFAULT_INBOX_DIR / DEFAULT_INBOX_FILE


def inbox_path_from_args(args: argparse.Namespace) -> Path:
    """从解析结果里取账本路径。"""

    return resolve_inbox_path(getattr(args, "file", None))


def load_ledger(path: Path, warn_stream=None) -> Ledger:
    """读取账本。个别损坏的行会跳过并给出警告，不会让命令崩溃。"""

    stream = warn_stream if warn_stream is not None else sys.stderr
    ledger = Ledger()
    if not path.exists():
        return ledger

    try:
        with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
            for line_no, raw_line in enumerate(handle, 1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    snippet = line if len(line) <= 60 else line[:57] + "..."
                    stream.write(
                        f"警告：第 {line_no} 行不是有效的 JSON，已跳过"
                        f"（{exc.msg}）：{snippet}\n"
                    )
                    ledger.broken_lines.append(line)
                    continue
                if not isinstance(item, dict):
                    stream.write(
                        f"警告：第 {line_no} 行不是一条错题记录，已跳过。\n"
                    )
                    ledger.broken_lines.append(line)
                    continue
                ledger.records.append(item)
    except OSError as exc:
        raise LedgerError(f"读取账本失败：{path}（{exc}）") from exc

    return ledger


def save_ledger(path: Path, ledger: Ledger) -> None:
    """先写临时文件，再整体替换，避免写到一半把账本弄坏。"""

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps(record, ensure_ascii=False)
            for record in ledger.records
        ]
        lines.extend(line for line in ledger.broken_lines if line.strip())
        text = "\n".join(lines)
        if text:
            text += "\n"

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                newline="\n",
                prefix=f".{path.name}.",
                suffix=".tmp",
                dir=str(path.parent),
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
            temp_path = None
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except OSError:
                    pass
    except OSError as exc:
        raise LedgerError(f"写入账本失败：{path}（{exc}）") from exc


def next_lesson_id(records: list[dict[str, Any]], moment: datetime) -> str:
    """生成当天的下一个编号，例如 L-20261211-01、L-20261211-02。"""

    date_part = moment.strftime("%Y%m%d")
    pattern = re.compile(rf"^L-{date_part}-(\d+)$")
    highest = 0
    for record in records:
        match = pattern.match(safe_text(record.get("id")).strip())
        if match:
            highest = max(highest, int(match.group(1)))
    return f"L-{date_part}-{highest + 1:02d}"


def find_open_duplicate(
    records: list[dict[str, Any]],
    skill: str,
    mistake: str,
) -> dict[str, Any] | None:
    """找一条技能和错误内容都相同的未处理错题。"""

    wanted_skill = collapse_whitespace(skill)
    wanted_mistake = collapse_whitespace(mistake)
    for record in records:
        if record_status(record) != "open":
            continue
        if (
            collapse_whitespace(record.get("skill")) == wanted_skill
            and collapse_whitespace(record.get("mistake")) == wanted_mistake
        ):
            return record
    return None


def build_lesson(
    lesson_id: str,
    moment: datetime,
    skill: str,
    mistake: str,
    correction: str,
    tier: str,
    project: str,
    evidence: str,
) -> dict[str, Any]:
    """拼出一条新错题记录。"""

    timestamp = format_moment(moment)
    return {
        "id": lesson_id,
        "created_at": timestamp,
        "updated_at": timestamp,
        "skill": skill,
        "mistake": mistake,
        "correction": correction,
        "tier": tier,
        "project": project,
        "evidence": evidence,
        "count": 1,
        "status": "open",
        "resolution": "",
    }


def print_lesson(record: dict[str, Any]) -> None:
    """用便于阅读的中文格式输出一条错题。"""

    lesson_id = safe_text(record.get("id")) or "(无编号)"
    status = record_status(record)
    skill = safe_text(record.get("skill")) or "(未填写技能)"
    tier = safe_text(record.get("tier")) or "(未填写档位)"
    sys.stdout.write(
        f"{lesson_id} [{status}] {skill}（{tier}）"
        f"累计出现 {record_count(record)} 次\n"
    )
    sys.stdout.write(f"  错误：{safe_text(record.get('mistake'))}\n")
    sys.stdout.write(f"  纠正：{safe_text(record.get('correction'))}\n")

    extras: list[str] = []
    project = safe_text(record.get("project")).strip()
    evidence = safe_text(record.get("evidence")).strip()
    if project:
        extras.append(f"项目：{project}")
    if evidence:
        extras.append(f"证据：{evidence}")
    if extras:
        sys.stdout.write("  " + "  ".join(extras) + "\n")

    resolution = safe_text(record.get("resolution")).strip()
    if resolution:
        sys.stdout.write(f"  处理说明：{resolution}\n")
    updated_at = safe_text(record.get("updated_at")).strip()
    if updated_at:
        sys.stdout.write(f"  更新时间：{updated_at}\n")


def command_add(args: argparse.Namespace) -> int:
    """新增一条错题，必要时合并到已有的未处理错题。"""

    try:
        skill = check_required_text(
            "--skill", args.skill, MAX_SKILL_LENGTH
        )
        mistake = check_required_text(
            "--mistake", args.mistake, MAX_MISTAKE_LENGTH
        )
        correction = check_required_text(
            "--correction", args.correction, MAX_CORRECTION_LENGTH
        )
        project = check_optional_text(
            "--project", args.project, MAX_PROJECT_LENGTH
        )
        evidence = check_optional_text(
            "--evidence", args.evidence, MAX_EVIDENCE_LENGTH
        )
    except ValidationError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 1

    if args.tier not in VALID_TIERS:
        sys.stderr.write(
            f"错误：--tier 的值「{args.tier}」不可用，"
            f"可选值：{'、'.join(VALID_TIERS)}。\n"
        )
        return 1

    path = inbox_path_from_args(args)
    try:
        ledger = load_ledger(path)
    except LedgerError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 1

    moment = now_local()
    duplicate = None
    if not args.no_dedup:
        duplicate = find_open_duplicate(ledger.records, skill, mistake)

    if duplicate is not None:
        duplicate["count"] = record_count(duplicate) + 1
        duplicate["updated_at"] = format_moment(moment)
        if (
            correction
            and collapse_whitespace(duplicate.get("correction")) != correction
        ):
            duplicate["correction"] = correction
        if (
            evidence
            and collapse_whitespace(duplicate.get("evidence")) != evidence
        ):
            duplicate["evidence"] = evidence
        try:
            save_ledger(path, ledger)
        except LedgerError as exc:
            sys.stderr.write(f"错误：{exc}\n")
            return 1
        lesson_id = safe_text(duplicate.get("id")) or "(无编号)"
        sys.stdout.write(
            f"已合并到已有错题 {lesson_id}"
            f"（累计出现 {duplicate['count']} 次）\n"
        )
        return 0

    lesson_id = next_lesson_id(ledger.records, moment)
    ledger.records.append(
        build_lesson(
            lesson_id,
            moment,
            skill,
            mistake,
            correction,
            args.tier,
            project,
            evidence,
        )
    )
    try:
        save_ledger(path, ledger)
    except LedgerError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 1

    sys.stdout.write(f"已记录错题 {lesson_id}。\n")
    return 0


def command_list(args: argparse.Namespace) -> int:
    """按状态和档位列出错题。"""

    path = inbox_path_from_args(args)
    try:
        ledger = load_ledger(path)
    except LedgerError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 1

    records = list(ledger.records)
    if args.status != "all":
        records = [
            record
            for record in records
            if record_status(record) == args.status
        ]
    if args.tier:
        records = [
            record
            for record in records
            if safe_text(record.get("tier")) == args.tier
        ]

    if args.json:
        sys.stdout.write(
            json.dumps(records, ensure_ascii=False, indent=2) + "\n"
        )
        return 0

    if not ledger.records:
        sys.stdout.write("暂无错题记录。\n")
        return 0
    if not records:
        sys.stdout.write("没有符合条件的错题记录。\n")
        return 0

    for record in records:
        print_lesson(record)
    return 0


def command_mark(args: argparse.Namespace) -> int:
    """更新一条错题的状态。"""

    if args.status not in VALID_STATUSES:
        sys.stderr.write(
            f"错误：--status 的值「{args.status}」不可用，"
            f"可选值：{'、'.join(VALID_STATUSES)}。\n"
        )
        return 1

    lesson_id = safe_text(args.lesson_id).strip()
    if not lesson_id:
        sys.stderr.write("错误：错题编号不能为空。\n")
        return 1

    note: str | None = None
    if args.note is not None:
        try:
            note = check_optional_text(
                "--note", args.note, MAX_RESOLUTION_LENGTH
            )
        except ValidationError as exc:
            sys.stderr.write(f"错误：{exc}\n")
            return 1

    path = inbox_path_from_args(args)
    try:
        ledger = load_ledger(path)
    except LedgerError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 1

    target = None
    for record in ledger.records:
        if safe_text(record.get("id")).strip() == lesson_id:
            target = record
            break

    if target is None:
        sys.stderr.write(
            f"错误：没有找到编号为 {lesson_id} 的错题记录。\n"
        )
        return 1

    target["status"] = args.status
    target["updated_at"] = format_moment(now_local())
    if note is not None:
        target["resolution"] = note

    try:
        save_ledger(path, ledger)
    except LedgerError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 1

    message = f"已把 {lesson_id} 的状态更新为 {args.status}。"
    if note:
        message += f"处理说明：{note}"
    sys.stdout.write(message + "\n")
    return 0


def command_summary(args: argparse.Namespace) -> int:
    """统计各状态的条数，并按档位和技能分组未处理错题。"""

    path = inbox_path_from_args(args)
    try:
        ledger = load_ledger(path)
    except LedgerError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 1

    statuses = {status: 0 for status in VALID_STATUSES}
    for record in ledger.records:
        statuses[record_status(record)] += 1

    groups: dict[tuple[str, str], dict[str, int]] = {}
    for record in ledger.records:
        if record_status(record) != "open":
            continue
        tier = safe_text(record.get("tier")).strip() or "(未填写档位)"
        skill = safe_text(record.get("skill")).strip() or "(未填写技能)"
        entry = groups.setdefault(
            (tier, skill), {"records": 0, "occurrences": 0}
        )
        entry["records"] += 1
        entry["occurrences"] += record_count(record)

    tier_order = {tier: index for index, tier in enumerate(VALID_TIERS)}
    ordered = sorted(
        groups.items(),
        key=lambda item: (
            tier_order.get(item[0][0], len(VALID_TIERS)),
            item[0][0],
            item[0][1],
        ),
    )

    if args.json:
        payload = {
            "total": len(ledger.records),
            "statuses": statuses,
            "open_groups": [
                {
                    "tier": tier,
                    "skill": skill,
                    "records": numbers["records"],
                    "occurrences": numbers["occurrences"],
                }
                for (tier, skill), numbers in ordered
            ],
        }
        sys.stdout.write(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        )
        return 0

    sys.stdout.write("错题本统计\n")
    sys.stdout.write(f"总记录：{len(ledger.records)} 条\n")
    for status in VALID_STATUSES:
        sys.stdout.write(f"  {status}：{statuses[status]} 条\n")

    if not ledger.records:
        sys.stdout.write("账本里还没有错题记录。\n")
        return 0
    if not ordered:
        sys.stdout.write("没有未处理的错题。\n")
        return 0

    sys.stdout.write("未处理错题按档位和技能分组：\n")
    for (tier, skill), numbers in ordered:
        sys.stdout.write(
            f"  [{tier}] {skill}：{numbers['records']} 条，"
            f"累计出现 {numbers['occurrences']} 次\n"
        )
    return 0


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
            "子命令:": "子命令：",
            "show this help message and exit": "显示帮助并退出",
        }
        for old, new in replacements.items():
            text = text.replace(old, new)
        return text

    def print_usage(self, file=None) -> None:
        self._print_message(
            self.format_usage().replace("usage:", "用法："), file
        )

    def error(self, message: str) -> None:
        message = re.sub(
            r"the following arguments are required: (.+)",
            lambda match: "缺少必填参数："
            + match.group(1).replace(", ", "、"),
            message,
        )
        message = re.sub(
            r"unrecognized arguments: (.+)",
            r"无法识别的参数：\1",
            message,
        )
        message = re.sub(
            r"argument (\S+): invalid choice: (.+?) \(choose from (.+?)\)",
            r"参数 \1 的值「\2」不可用，可选值：\3",
            message,
        )
        message = re.sub(
            r"invalid choice: (.+?) \(choose from (.+?)\)",
            r"值「\1」不可用，可选值：\2",
            message,
        )
        message = re.sub(r"argument (\S+):", r"参数 \1：", message)
        self.print_usage(sys.stderr)
        sys.stderr.write(f"参数错误：{message}\n")
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    """创建命令行参数解析器。"""

    file_option = argparse.ArgumentParser(add_help=False)
    file_option.add_argument(
        "--file",
        metavar="路径",
        default=argparse.SUPPRESS,
        help=(
            "账本文件路径；不写时先看环境变量 BLUE_SKILLHUB_INBOX，"
            "再看默认位置 ~/.blue-skillhub/evolution-inbox.jsonl"
        ),
    )

    parser = ChineseArgumentParser(
        description="记录和查看本机错题本，方便把平时的纠错沉淀成规则。",
        parents=[file_option],
    )
    subparsers = parser.add_subparsers(
        dest="command",
        title="子命令",
        required=True,
    )

    add_parser = subparsers.add_parser(
        "add",
        parents=[file_option],
        help="新增一条错题记录",
        description="新增一条错题；默认会把重复的未处理错题合并。",
    )
    add_parser.add_argument(
        "--skill", required=True, metavar="名称", help="出错的技能或脚本名"
    )
    add_parser.add_argument(
        "--mistake",
        required=True,
        metavar="错误内容",
        help="当时出了什么错（最多 300 字）",
    )
    add_parser.add_argument(
        "--correction",
        required=True,
        metavar="纠正内容",
        help="用户纠正了什么或实际怎么改对的（最多 300 字）",
    )
    add_parser.add_argument(
        "--tier",
        required=True,
        choices=VALID_TIERS,
        metavar="档位",
        help="建议档位：script、skill、shared、project",
    )
    add_parser.add_argument(
        "--project",
        default="",
        metavar="项目",
        help="可选项目简称（最多 80 字）",
    )
    add_parser.add_argument(
        "--evidence",
        default="",
        metavar="证据",
        help="可选证据标识或命令简述（最多 160 字）",
    )
    add_parser.add_argument(
        "--no-dedup",
        action="store_true",
        help="即使有相同的未处理错题也新建一条",
    )

    list_parser = subparsers.add_parser(
        "list",
        parents=[file_option],
        help="列出错题记录",
        description="按状态和档位列出错题记录。",
    )
    list_parser.add_argument(
        "--status",
        choices=VALID_STATUS_FILTERS,
        default="open",
        metavar="状态",
        help="按状态筛选，默认 open；all 表示全部",
    )
    list_parser.add_argument(
        "--tier",
        choices=VALID_TIERS,
        metavar="档位",
        help="按档位筛选",
    )
    list_parser.add_argument(
        "--json", action="store_true", help="以 JSON 格式输出"
    )

    mark_parser = subparsers.add_parser(
        "mark",
        parents=[file_option],
        help="更新一条错题的状态",
        description="更新错题状态，可以顺便写处理说明。",
    )
    mark_parser.add_argument(
        "lesson_id", metavar="错题编号", help="例如 L-20261211-01"
    )
    mark_parser.add_argument(
        "--status",
        required=True,
        choices=VALID_STATUSES,
        metavar="状态",
        help="新的状态：open、applied、rejected、project_only",
    )
    mark_parser.add_argument(
        "--note",
        default=None,
        metavar="说明",
        help="处理说明或拒绝原因（最多 300 字）",
    )

    summary_parser = subparsers.add_parser(
        "summary",
        parents=[file_option],
        help="统计各状态和未处理分组",
        description="统计各状态的条数，并列出未处理错题的分组。",
    )
    summary_parser.add_argument(
        "--json", action="store_true", help="以 JSON 格式输出"
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """程序入口，返回退出码。"""

    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "add": command_add,
        "list": command_list,
        "mark": command_mark,
        "summary": command_summary,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
