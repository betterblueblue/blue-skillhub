#!/usr/bin/env python3
"""把 shared/ 下的真源文件同步到各技能目录里的副本。

仓库里的共享规则和共享脚本只有一个真源，技能目录里的副本都由本脚本生成。
要改共享内容，先改 shared/ 下的真源，再运行本脚本，不要手改副本。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


# 真源相对路径 → 需要与真源保持一致的技能内副本路径。
SYNC_MAP: dict[str, tuple[str, ...]] = {
    "shared/rules.md": (
        "skills/spec-brief/references/rules.md",
        "skills/ui-design/references/rules.md",
        "skills/wave-dispatch/references/rules.md",
        "skills/verify-adversarial/references/rules.md",
        "skills/impact-guard/references/rules.md",
        "skills/evolve-skills/references/rules.md",
    ),
    "shared/worker-rules.md": (
        "skills/ask-blue/references/worker-rules.md",
        "skills/wave-dispatch/references/worker-rules.md",
        "skills/impact-guard/references/worker-rules.md",
    ),
    "shared/brain-rules.md": (
        "skills/ask-blue/references/brain-rules.md",
    ),
    "shared/scripts/check_ui_tokens.py": (
        "skills/ui-design/scripts/check_ui_tokens.py",
        "skills/verify-adversarial/scripts/check_ui_tokens.py",
    ),
}
SYNC_HINT = "请运行 python scripts/sync_shared_assets.py 同步后再试。"


def normalize_newlines(text: str) -> str:
    """把三种换行符统一成 \n，避免不同平台检出时把换行差异当成内容差异。"""

    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_normalized(path: Path) -> str:
    """按 UTF-8 读取文件，并统一换行符。"""

    return normalize_newlines(path.read_text(encoding="utf-8-sig"))


def expected_copies(root: Path) -> int:
    """统计真源存在时需要核对的副本数量。"""

    return sum(
        len(targets)
        for source, targets in SYNC_MAP.items()
        if (root / source).is_file()
    )


def check_synced_assets(root: Path) -> list[str]:
    """检查技能目录里的副本是否与真源一致。

    真源不存在时（例如最小化测试夹具只放了少量文件），跳过该真源，
    避免把“夹具里没有这个文件”误报成同步错误。
    """

    errors: list[str] = []
    for source, targets in SYNC_MAP.items():
        source_path = root / source
        if not source_path.is_file():
            continue
        try:
            source_text = read_normalized(source_path)
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"{source}：真源读取失败（{exc}）。")
            continue

        for target in targets:
            target_path = root / target
            if not target_path.is_file():
                errors.append(f"{target}：缺少共享文件副本。{SYNC_HINT}")
                continue
            try:
                target_text = read_normalized(target_path)
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"{target}：副本读取失败（{exc}）。")
                continue
            if target_text != source_text:
                errors.append(
                    f"{target}：内容与真源 {source} 不一致。{SYNC_HINT}"
                )
    return errors


def sync_assets(root: Path) -> tuple[int, int]:
    """把真源内容写入全部副本，返回（更新数，已一致数）。"""

    updated = 0
    unchanged = 0
    for source, targets in SYNC_MAP.items():
        source_path = root / source
        if not source_path.is_file():
            continue
        try:
            source_text = read_normalized(source_path)
        except (OSError, UnicodeDecodeError) as exc:
            sys.stderr.write(f"真源读取失败，已跳过：{source}（{exc}）\n")
            continue

        for target in targets:
            target_path = root / target
            if target_path.is_file():
                try:
                    if read_normalized(target_path) == source_text:
                        unchanged += 1
                        continue
                except (OSError, UnicodeDecodeError):
                    # 副本损坏或读不了时直接重写，后续可以再跑检查确认。
                    pass
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(source_text, encoding="utf-8", newline="\n")
            updated += 1
    return updated, unchanged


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


def default_root() -> Path:
    """脚本位于仓库根目录的 scripts/ 下，向上 1 层就是仓库根目录。"""

    return Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    root = default_root()
    parser = ChineseArgumentParser(
        description="把 shared/ 下的真源文件同步到各技能目录里的副本。",
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=str(root),
        help=f"仓库根目录，默认是 {root}",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="只检查副本与真源是否一致，不写文件",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        sys.stderr.write(f"参数错误：仓库根目录不存在：{root}\n")
        return 1

    if args.check:
        errors = check_synced_assets(root)
        if errors:
            for message in errors:
                sys.stdout.write(f"[失败] {message}\n")
            sys.stdout.write(
                f"共享文件检查未通过，共发现 {len(errors)} 处差异。"
                f"{SYNC_HINT}\n"
            )
            return 1
        sys.stdout.write(
            f"共享文件检查通过：{expected_copies(root)} 个技能内副本与真源一致。\n"
        )
        return 0

    updated, unchanged = sync_assets(root)
    sys.stdout.write(
        f"同步完成：更新 {updated} 个副本，{unchanged} 个副本本来已一致。\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
