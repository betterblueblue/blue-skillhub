"""check_terms.py 的单元测试。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "verify-adversarial" / "scripts"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "check_terms",
        SCRIPTS_DIR / "check_terms.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check_terms = load_module()


SPEC_TEXT = """# 示例规格

## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C01 | 登录 | 保留 | 原版 | 保留登录 |

## 术语表

| 原始术语 | 界面文案 | 说明 |
| --- | --- | --- |
| 金刚区 | 快捷入口 | 首页入口区域 |
| 透传 | 传递 | 后台参数传递 |

## 设计与视觉基线

- 原型或设计素材目录：`prototype/`，不要直接扫描。
- 页面实现时参考正文里的 `src/pages`，这里只是举例。
"""


def write_spec(tmp_path: Path, text: str = SPEC_TEXT) -> Path:
    path = tmp_path / "SPEC.md"
    path.write_text(text, encoding="utf-8")
    return path


def write_file(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_terms_and_material_paths_from_spec(tmp_path):
    spec = write_spec(tmp_path)
    terms, materials = check_terms.terms_from_spec(spec)
    assert terms == ["金刚区", "透传"]
    assert materials == ["prototype"]


def test_material_paths_only_come_from_material_lines(tmp_path):
    spec = write_spec(
        tmp_path,
        """# 规格

## 设计与视觉基线

原型素材目录：`prototype/`

页面目录参考 `src/pages`，正文另外提到 `src/components`。

素材路径：`design/assets/`
""",
    )
    materials = check_terms.material_paths_from_spec(spec.read_text(encoding="utf-8"))
    assert materials == ["prototype", "design/assets"]
    assert "src/pages" not in materials


def test_spec_without_term_table_reports_error(tmp_path):
    spec = write_spec(
        tmp_path,
        "# 规格\n\n## 能力取舍\n\n| 编号 | 能力 | 决策 |\n| --- | --- | --- |\n",
    )
    try:
        check_terms.terms_from_spec(spec)
    except ValueError as exc:
        assert "术语表" in str(exc)
    else:
        raise AssertionError("缺少术语表时应该报错")


def test_spec_with_no_terms_is_valid(tmp_path):
    spec = write_spec(
        tmp_path,
        """# 规格

## 术语表

| 原始术语 | 界面文案 | 说明 |
| --- | --- | --- |
| 无 | 无 | 无界面术语 |
""",
    )
    terms, _ = check_terms.terms_from_spec(spec)
    assert terms == []

    root = tmp_path / "project"
    root.mkdir()
    write_file(root, "src/App.vue", "<div>正常</div>\n")
    code = check_terms.main(["--spec", str(spec), "--root", str(root)])
    assert code == 0


def test_header_only_term_table_with_marker_is_valid(tmp_path):
    spec = write_spec(
        tmp_path,
        """# 规格

## 术语表

| 原始术语 | 界面文案 | 说明 |
| --- | --- | --- |

无术语，表格保留。
""",
    )
    terms, _ = check_terms.terms_from_spec(spec)
    assert terms == []

    root = tmp_path / "project"
    root.mkdir()
    write_file(root, "src/App.vue", "<div>正常</div>\n")
    assert check_terms.main(["--spec", str(spec), "--root", str(root)]) == 0


def test_source_term_in_capability_table_fails(tmp_path):
    spec = write_spec(
        tmp_path,
        """# 规格

## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C06 | 金刚区展示 | 保留 | 用户确认 | 首页入口 |

## 术语表

| 原始术语 | 界面文案 | 说明 |
| --- | --- | --- |
| 金刚区 | 快捷入口 | 首页入口区域 |
""",
    )
    root = tmp_path / "project"
    root.mkdir()
    write_file(root, "src/App.vue", "<div>快捷入口</div>\n")

    code = check_terms.main(["--spec", str(spec), "--root", str(root)])
    assert code == 1


def test_source_term_message_is_clear(tmp_path, capsys):
    spec = write_spec(
        tmp_path,
        """# 规格

## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C06 | 金刚区展示 | 保留 | 用户确认 | 首页入口 |

## 术语表

| 原始术语 | 界面文案 | 说明 |
| --- | --- | --- |
| 金刚区 | 快捷入口 | 首页入口区域 |
""",
    )
    root = tmp_path / "project"
    root.mkdir()
    write_file(root, "src/App.vue", "<div>快捷入口</div>\n")

    check_terms.main(["--spec", str(spec), "--root", str(root)])
    captured = capsys.readouterr()
    assert "[源头命中]" in captured.out
    assert "C06 金刚区展示" in captured.out
    assert "「金刚区」" in captured.out


def test_source_term_is_checked_in_terms_mode_too(tmp_path):
    spec = write_spec(
        tmp_path,
        """# 规格

## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C06 | 金刚区展示 | 保留 | 用户确认 | 首页入口 |
""",
    )
    root = tmp_path / "project"
    root.mkdir()
    write_file(root, "src/App.vue", "<div>正常</div>\n")

    code = check_terms.main(
        ["--spec", str(spec), "--terms", "金刚区", "--root", str(root)]
    )
    assert code == 1


def test_comment_lines_are_skipped(tmp_path):
    text = """<template>
  <!-- 金刚区 -->
  <div>金刚区</div>
  // 透传
  <span>正常内容</span>
</template>
"""
    hits = check_terms.scan_text(text, ["金刚区", "透传"], "Demo.vue")
    assert len(hits) == 1
    assert hits[0].line_no == 3
    assert hits[0].term == "金刚区"


def test_star_prefixed_template_text_is_scanned(tmp_path):
    text = """<template>
  * 透传
  <span>正常内容</span>
</template>
"""
    hits = check_terms.scan_text(text, ["透传"], "Demo.wxml")
    assert [(hit.line_no, hit.term) for hit in hits] == [(2, "透传")]


def test_comment_after_code_does_not_hide_real_text(tmp_path):
    text = """<!-- 说明 --> <div>金刚区</div>
/* 透传 */ const title = '透传';
const url = "https://example.com/a"; // 金刚区
"""
    hits = check_terms.scan_text(text, ["金刚区", "透传"], "Demo.vue")
    assert [(hit.line_no, hit.term) for hit in hits] == [
        (1, "金刚区"),
        (2, "透传"),
    ]


def test_pages_json_and_manifest_json_are_scanned(tmp_path):
    write_file(tmp_path, "pages.json", '{"title": "金刚区"}\n')
    write_file(tmp_path, "manifest.json", '{"name": "透传"}\n')

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区", "透传"])
    assert errors == []
    assert scanned == 2
    assert sorted(hit.relative_path for hit in hits) == ["manifest.json", "pages.json"]


def test_router_menu_locale_and_constants_files_are_scanned(tmp_path):
    write_file(tmp_path, "src/router/index.ts", "export const p = '/金刚区';\n")
    write_file(tmp_path, "src/menus/main.js", "export default ['透传'];\n")
    write_file(tmp_path, "src/locale/zh.json", '{"title": "金刚区"}\n')
    write_file(tmp_path, "src/constants/theme.ts", "export const t = '透传';\n")

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区", "透传"])
    assert errors == []
    assert scanned == 4
    assert len(hits) == 4


def test_plain_source_file_is_not_scanned(tmp_path):
    write_file(tmp_path, "src/utils/helper.ts", "export const t = '金刚区';\n")
    write_file(tmp_path, "src/App.vue", "<div>正常</div>\n")

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区"])
    assert errors == []
    assert scanned == 1
    assert hits == []


def test_scan_project_skips_default_and_extra_directories(tmp_path):
    write_file(
        tmp_path,
        "src/App.vue",
        "<template><div>正常页面</div></template>\n",
    )
    write_file(
        tmp_path,
        "src/Bad.tsx",
        "export const title = '金刚区';\n",
    )
    write_file(
        tmp_path,
        "node_modules/pkg/Demo.vue",
        "<div>金刚区</div>\n",
    )
    write_file(
        tmp_path,
        "prototype/demo.vue",
        "<div>金刚区</div>\n",
    )
    write_file(
        tmp_path,
        "mock/demo.jsx",
        "const x = '金刚区';\n",
    )
    write_file(
        tmp_path,
        "README.md",
        "金刚区\n",
    )

    hits, errors, scanned = check_terms.scan_project(
        tmp_path,
        ["金刚区"],
        ["prototype", "mock"],
    )
    assert errors == []
    assert scanned == 2
    assert [hit.relative_path for hit in hits] == ["src/Bad.tsx"]


def test_case_insensitive_matching(tmp_path):
    hits = check_terms.scan_text("const x = 'KINGKONG';", ["KingKong"], "x.tsx")
    assert len(hits) == 1


def test_term_arguments_split_chinese_punctuation():
    terms = check_terms.parse_term_arguments(["金刚区，透传、推荐位"])
    assert terms == ["金刚区", "透传", "推荐位"]


def test_main_limits_output_to_twenty_hits(tmp_path, capsys):
    root = tmp_path / "project"
    root.mkdir()
    lines = "\n".join(f"<div>金刚区 {index}</div>" for index in range(25))
    write_file(root, "src/List.vue", lines + "\n")

    code = check_terms.main(["--terms", "金刚区", "--root", str(root)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out.count("[命中]") == 20
    assert "另有 5 处命中" in captured.out


def test_cli_mode_b_exit_codes(tmp_path):
    root = tmp_path / "project"
    write_file(root, "src/App.vue", "<div>正常</div>\n")

    script = SCRIPTS_DIR / "check_terms.py"
    result = subprocess.run(
        [sys.executable, str(script), "--terms", "金刚区", "--root", str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0

    write_file(root, "src/Bad.vue", "<div>金刚区</div>\n")
    result = subprocess.run(
        [sys.executable, str(script), "--terms", "金刚区", "--root", str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "src/Bad.vue:1" in result.stdout


def test_cli_mode_a_with_spec(tmp_path):
    root = tmp_path / "project"
    write_file(root, "src/App.vue", "<div>透传</div>\n")
    spec = write_spec(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "check_terms.py"),
            "--spec",
            str(spec),
            "--root",
            str(root),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "透传" in result.stdout


def test_missing_arguments_returns_one(tmp_path):
    code = check_terms.main(["--root", str(tmp_path)])
    assert code == 1


def test_wxml_files_are_scanned(tmp_path):
    write_file(tmp_path, "pages/index/index.wxml", "<view>金刚区</view>\n")

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区"])
    assert errors == []
    assert scanned == 1
    assert [hit.relative_path for hit in hits] == ["pages/index/index.wxml"]


def test_columns_file_in_feature_directory_is_scanned(tmp_path):
    write_file(
        tmp_path,
        "src/features/order/columns.ts",
        "export const columns = [{ title: '金刚区' }];\n",
    )

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区"])
    assert errors == []
    assert scanned == 1
    assert [hit.relative_path for hit in hits] == ["src/features/order/columns.ts"]


def test_schemas_directory_is_scanned(tmp_path):
    write_file(tmp_path, "src/schemas/order.ts", "export const label = '金刚区';\n")

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区"])
    assert errors == []
    assert scanned == 1
    assert [hit.relative_path for hit in hits] == ["src/schemas/order.ts"]


def test_file_name_stem_is_matched(tmp_path):
    write_file(
        tmp_path,
        "src/features/order/order.columns.ts",
        "export const title = '金刚区';\n",
    )
    write_file(
        tmp_path,
        "src/features/order/userColumns.ts",
        "export const title = '金刚区';\n",
    )
    write_file(
        tmp_path,
        "src/features/order/messages.ts",
        "export const title = '金刚区';\n",
    )

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区"])
    assert errors == []
    assert scanned == 3
    assert sorted(hit.relative_path for hit in hits) == [
        "src/features/order/messages.ts",
        "src/features/order/order.columns.ts",
        "src/features/order/userColumns.ts",
    ]


def test_test_directories_and_test_files_are_not_scanned(tmp_path):
    write_file(tmp_path, "tests/schema.ts", "const title = '金刚区';\n")
    write_file(tmp_path, "src/__tests__/columns.ts", "const title = '金刚区';\n")
    write_file(
        tmp_path,
        "src/features/order/columns.test.ts",
        "const title = '金刚区';\n",
    )
    write_file(
        tmp_path,
        "src/features/order/order.spec.ts",
        "const title = '金刚区';\n",
    )

    hits, errors, scanned = check_terms.scan_project(tmp_path, ["金刚区"])
    assert errors == []
    assert scanned == 0
    assert hits == []
