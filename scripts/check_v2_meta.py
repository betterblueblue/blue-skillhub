#!/usr/bin/env python3
"""检查仓库/V2 根目录下技能的元信息、引用文件和文档用词。

默认检查脚本所在的仓库根目录。
"""

from __future__ import annotations

import argparse
import glob
import importlib.util
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


try:
    import yaml
except ImportError:  # 没有安装 PyYAML 时使用简单解析
    yaml = None


REQUIRED_FIELDS = ("name", "description", "allowed-tools")
BANNED_WORDS = ("落盘", "收口", "打穿", "闭环", "拉齐", "赋能", "透传", "颗粒度")
# 保留在 skills/ 下的独立工具技能：只检查 SKILL.md 的 frontmatter，
# 不做相对引用校验，也不扫描它们的历史文档用词。
UTILITY_SKILLS = frozenset(
    {"prompt-refiner", "wordmirror", "whydump", "blue-interview"}
)
PROHIBITION_RE = re.compile(r"严禁|禁用|不要用|不写|违禁词")
QUOTE_CHARS = "\"'`「」『』“”‘’《》〈〉"

# 防止文档越改越胖：行数上限、字符数上限。
SHARED_DOC_LIMITS: dict[str, tuple[int, int]] = {
    "shared/rules.md": (22, 800),
    "shared/worker-rules.md": (15, 600),
    "shared/brain-rules.md": (50, 1800),
}
CORE_SKILL_LIMIT_OVERRIDES: dict[str, tuple[int, int]] = {
    "ask-blue": (40, 1600),
}
DEFAULT_CORE_SKILL_LIMIT: tuple[int, int] = (170, 5500)
SIZE_LIMIT_ADVICE = "请合并精简旧条款，或把可自动判定的规则改写成检查脚本。"
EXAMPLE_PREFIX_RE = re.compile(r"(?:如|例如|比如|包括|诸如)\s*[:：]\s*$|[:：]\s*$")

INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
LINK_REF_RE = re.compile(
    r"\]\(\s*([^)\s]+?)(?:\s+[\"'][^)]*[\"'])?\s*\)"
)
REF_EXTENSIONS = (".md", ".py", ".html")
REF_PREFIXES = ("templates/", "references/", "hooks/", "scripts/", "../", "_shared/")
PLACEHOLDER_CHARS = "{}<>"
BLOCK_SCALAR_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*([|>][+-]?)\s*$")


@dataclass
class CheckResult:
    """检查结果。"""

    errors: list[str] = field(default_factory=list)
    checked_skills: int = 0
    checked_files: int = 0

    @property
    def failed(self) -> bool:
        return bool(self.errors)


@dataclass
class Frontmatter:
    """拆开的 YAML 头和正文。"""

    meta: dict[str, Any]
    body: str
    errors: list[str]


def split_frontmatter(text: str) -> Frontmatter:
    """拆分 YAML frontmatter 和正文。"""

    normalized = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.splitlines()
    if not lines or lines[0].strip() != "---":
        return Frontmatter(
            meta={},
            body=normalized,
            errors=["缺少 YAML frontmatter，文件第一行应该是 ---。"],
        )

    end_index: int | None = None
    for index in range(1, len(lines)):
        if lines[index].strip() in {"---", "..."}:
            end_index = index
            break

    if end_index is None:
        return Frontmatter(
            meta={},
            body=normalized,
            errors=["YAML frontmatter 没有结束标记 ---。"],
        )

    raw_header = "\n".join(lines[1:end_index])
    body = "\n".join(lines[end_index + 1 :])
    errors: list[str] = []

    if yaml is not None:
        try:
            meta = yaml.safe_load(raw_header) or {}
        except Exception as exc:  # PyYAML 的异常类型较多，这里统一处理
            return Frontmatter(
                meta={},
                body=body,
                errors=[f"YAML frontmatter 解析失败：{exc}"],
            )
    else:
        meta = parse_simple_yaml(raw_header)

    if not isinstance(meta, dict):
        errors.append("YAML frontmatter 必须是键值对形式。")
        meta = {}

    return Frontmatter(meta=meta, body=body, errors=errors)


def parse_simple_yaml(raw_header: str) -> dict[str, Any]:
    """没有 PyYAML 时的简单键值解析。"""

    meta: dict[str, Any] = {}
    current_key: str | None = None
    lines = raw_header.splitlines()
    index = 0

    while index < len(lines):
        line = lines[index]
        index += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        block = BLOCK_SCALAR_RE.match(line)
        if block:
            # 支持 description: > 和多行 | 写法，读取下面的缩进内容。
            current_key = block.group(1)
            style = block.group(2)
            block_lines: list[str] = []
            while index < len(lines):
                following = lines[index]
                if following.strip() and not following[:1].isspace():
                    break
                block_lines.append(following.strip())
                index += 1
            if style.startswith(">"):
                meta[current_key] = " ".join(
                    part for part in block_lines if part
                )
            else:
                meta[current_key] = "\n".join(block_lines).strip()
            continue

        match = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if match:
            current_key = match.group(1)
            value = match.group(2).strip()
            if value.startswith("[") and value.endswith("]"):
                items = [
                    item.strip().strip("'\"")
                    for item in value[1:-1].split(",")
                    if item.strip()
                ]
                meta[current_key] = items
            elif value:
                meta[current_key] = value.strip("'\"")
            else:
                meta[current_key] = []
            continue

        item_match = re.match(r"^\s*-\s+(.+)$", line)
        if item_match and current_key:
            if not isinstance(meta.get(current_key), list):
                meta[current_key] = []
            meta[current_key].append(item_match.group(1).strip().strip("'\""))

    return meta


def is_non_empty(value: Any) -> bool:
    """判断字段是否有实际内容。"""

    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) > 0
    return True


def validate_frontmatter(
    skill_dir: Path,
    frontmatter: Frontmatter,
    relative_file: str,
) -> list[str]:
    """检查必填字段和技能名。"""

    errors = list(frontmatter.errors)
    meta = frontmatter.meta

    for key in REQUIRED_FIELDS:
        if key not in meta:
            errors.append(f"{relative_file}：frontmatter 缺少必填字段「{key}」。")
        elif not is_non_empty(meta.get(key)):
            errors.append(f"{relative_file}：frontmatter 字段「{key}」不能为空。")

    name = meta.get("name")
    if is_non_empty(name):
        if not isinstance(name, str):
            errors.append(f"{relative_file}：字段「name」必须是字符串。")
        elif name.strip() != skill_dir.name:
            errors.append(
                f"{relative_file}：字段「name」是「{name.strip()}」，"
                f"与目录名「{skill_dir.name}」不一致。"
            )

    return errors


def normalize_reference(value: str) -> str:
    """统一引用路径写法。"""

    path = value.strip().replace("\\", "/")
    path = re.sub(r"/+", "/", path)
    while path.startswith("./"):
        path = path[2:]
    return path


def extract_references(body: str) -> list[str]:
    """从正文里取出需要校验的相对文件引用。"""

    references: list[str] = []
    for pattern in (INLINE_CODE_RE, LINK_REF_RE):
        for match in pattern.finditer(body):
            raw = match.group(1).strip()
            if "://" in raw:
                continue
            raw = raw.split("#", 1)[0].strip()
            if not raw:
                continue
            if any(char in raw for char in PLACEHOLDER_CHARS):
                continue
            if not raw.lower().endswith(REF_EXTENSIONS):
                continue
            reference = normalize_reference(raw)
            if not reference.startswith(REF_PREFIXES):
                continue
            if reference not in references:
                references.append(reference)
    return references


def reference_exists(skill_dir: Path, reference: str) -> bool:
    """判断相对引用指向的文件是否存在。"""

    target = skill_dir / reference
    if any(char in reference for char in "*?["):
        return any(
            Path(match).is_file()
            for match in glob.glob(str(target))
        )
    return target.is_file()


def is_outside_skill(reference: str) -> bool:
    """判断引用是否跳出了技能目录。

    技能必须能单独安装：正文只能引用自己目录里的文件，
    以 ../ 开头或指向 _shared/ 的引用都算跨目录。
    """

    return (
        reference.startswith("../")
        or reference.startswith("_shared/")
        or "/_shared/" in reference
    )


def check_skill_file(
    skill_dir: Path,
    file_path: Path,
    root: Path,
    check_references: bool = True,
) -> list[str]:
    """检查一个 SKILL.md 的 frontmatter，必要时再查相对引用。"""

    relative_file = file_path.relative_to(root).as_posix()
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{relative_file}：读取失败（{exc}）。"]

    frontmatter = split_frontmatter(text)
    errors = validate_frontmatter(skill_dir, frontmatter, relative_file)

    if not check_references:
        return errors

    for reference in extract_references(frontmatter.body):
        if is_outside_skill(reference):
            errors.append(
                f"{relative_file}：核心技能必须自包含，"
                f"不能跨目录引用技能外部文件：{reference}"
            )
            continue
        if not reference_exists(skill_dir, reference):
            errors.append(
                f"{relative_file}：引用的文件不存在：{reference}"
            )

    return errors


def check_size_limits(
    file_path: Path,
    root: Path,
    max_lines: int,
    max_chars: int,
) -> list[str]:
    """检查一个文档的行数和字符数是否超过上限。"""

    relative_file = file_path.relative_to(root).as_posix()
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{relative_file}：读取失败（{exc}）。"]

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    line_count = len(normalized.splitlines())
    char_count = len(normalized)

    errors: list[str] = []
    if line_count > max_lines:
        errors.append(
            f"{relative_file}：行数 {line_count} 超过上限 {max_lines} 行，"
            f"内容太长了。{SIZE_LIMIT_ADVICE}"
        )
    if char_count > max_chars:
        errors.append(
            f"{relative_file}：字符数 {char_count} 超过上限 {max_chars}，"
            f"内容太长了。{SIZE_LIMIT_ADVICE}"
        )
    return errors


def occurrence_is_exempt(line: str, word: str, start: int, end: int) -> bool:
    """判断某一处违禁词是否属于明确的反例说明。"""

    if not PROHIBITION_RE.search(line):
        return False

    before = line[start - 1] if start > 0 else ""
    after = line[end] if end < len(line) else ""
    if before in QUOTE_CHARS and after in QUOTE_CHARS:
        return True

    prefix = line[:start]
    return EXAMPLE_PREFIX_RE.search(prefix) is not None


def check_banned_words(file_path: Path, root: Path) -> list[str]:
    """检查一个 Markdown 文件里的违禁词。"""

    relative_file = file_path.relative_to(root).as_posix()
    try:
        text = file_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        return [f"{relative_file}：读取失败（{exc}）。"]

    errors: list[str] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        for word in BANNED_WORDS:
            for match in re.finditer(re.escape(word), line):
                if occurrence_is_exempt(line, word, match.start(), match.end()):
                    continue
                excerpt = line.strip()
                if len(excerpt) > 100:
                    excerpt = excerpt[:97] + "..."
                errors.append(
                    f"{relative_file}:{line_no}：出现违禁词「{word}」：{excerpt}"
                )
    return errors


def markdown_files_to_check(root: Path) -> list[Path]:
    """列出需要检查违禁词的 Markdown 文件。

    独立工具技能（UTILITY_SKILLS）有自己的历史文档，整目录跳过。
    """

    files: list[Path] = []
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for path in sorted(skills_dir.rglob("*.md")):
            relative = path.relative_to(skills_dir)
            if relative.parts and relative.parts[0] in UTILITY_SKILLS:
                continue
            files.append(path)

    readme = root / "README.md"
    if readme.is_file():
        files.append(readme)

    # shared/ 下的真源文件也会被复制进各技能，用词必须一起检查。
    shared_dir = root / "shared"
    if shared_dir.is_dir():
        files.extend(sorted(shared_dir.rglob("*.md")))

    # 安装说明和示例文档也是用户直接读到的内容，同样检查用词。
    setup_guide = root / "prompt" / "setup-blue-skillhub.md"
    if setup_guide.is_file():
        files.append(setup_guide)

    examples_dir = root / "examples"
    if examples_dir.is_dir():
        files.extend(sorted(examples_dir.rglob("*.md")))

    # 优先扫描 docs/adapters，同时兼容旧目录 adapters，方便测试夹具继续使用。
    for adapters_name in ("docs/adapters", "adapters"):
        adapters_dir = root / adapters_name
        if adapters_dir.is_dir():
            files.extend(sorted(adapters_dir.glob("*.md")))

    unique: list[Path] = []
    seen: set[str] = set()
    for file_path in files:
        key = str(file_path.resolve())
        if key in seen:
            continue
        seen.add(key)
        unique.append(file_path)
    return unique


def load_sync_module():
    """加载同目录下的共享文件同步模块。

    直接运行脚本时，脚本所在目录已经在 sys.path 里；
    被测试用 importlib 按文件路径动态加载时不一定在，所以再按文件路径加载一次。
    """

    try:
        import sync_shared_assets as module

        return module
    except ImportError:
        pass

    module_path = Path(__file__).resolve().parent / "sync_shared_assets.py"
    if not module_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(
        "sync_shared_assets",
        module_path,
    )
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_v2(root: Path) -> CheckResult:
    """检查整个仓库/V2 根目录。"""

    result = CheckResult()
    skills_dir = root / "skills"
    if not skills_dir.is_dir():
        result.errors.append(f"找不到技能目录：{skills_dir}")
        return result

    skill_dirs = sorted(
        directory
        for directory in skills_dir.iterdir()
        if directory.is_dir() and not directory.name.startswith(("_", "."))
    )
    if not skill_dirs:
        result.errors.append(f"技能目录里没有任何技能：{skills_dir}")
        return result

    for skill_dir in skill_dirs:
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.is_file():
            relative = skill_dir.relative_to(root).as_posix()
            result.errors.append(f"{relative}：缺少 SKILL.md。")
            continue
        result.checked_skills += 1
        result.errors.extend(
            check_skill_file(
                skill_dir,
                skill_file,
                root,
                check_references=skill_dir.name not in UTILITY_SKILLS,
            )
        )
        if skill_dir.name not in UTILITY_SKILLS:
            max_lines, max_chars = CORE_SKILL_LIMIT_OVERRIDES.get(
                skill_dir.name,
                DEFAULT_CORE_SKILL_LIMIT,
            )
            result.errors.extend(
                check_size_limits(skill_file, root, max_lines, max_chars)
            )

    for relative_path, (max_lines, max_chars) in SHARED_DOC_LIMITS.items():
        shared_file = root / relative_path
        if shared_file.is_file():
            result.errors.extend(
                check_size_limits(shared_file, root, max_lines, max_chars)
            )

    # 技能目录里的副本必须和 shared/ 真源完全一致，避免副本各自漂移。
    sync_module = load_sync_module()
    if sync_module is None:
        result.errors.append(
            "找不到 scripts/sync_shared_assets.py，"
            "无法核对共享文件副本是否与真源一致。"
        )
    else:
        result.errors.extend(sync_module.check_synced_assets(root))

    for file_path in markdown_files_to_check(root):
        result.checked_files += 1
        result.errors.extend(check_banned_words(file_path, root))

    return result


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
        description="检查仓库/V2 根目录下技能的 frontmatter、引用文件和文档用词。",
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=str(root),
        help=f"仓库/V2 根目录，默认是 {root}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        sys.stderr.write(f"参数错误：仓库/V2 根目录不存在：{root}\n")
        return 1

    result = check_v2(root)
    for message in result.errors:
        sys.stdout.write(f"[失败] {message}\n")

    if result.failed:
        sys.stdout.write(f"检查未通过，共发现 {len(result.errors)} 个问题。\n")
        return 1

    sys.stdout.write(
        f"检查通过：{result.checked_skills} 个技能、"
        f"{result.checked_files} 个 Markdown 文件都没有问题。\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
