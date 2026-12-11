"""check_ui_tokens.py 的单元测试。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "verify-adversarial" / "scripts"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "check_ui_tokens",
        SCRIPTS_DIR / "check_ui_tokens.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ui_tokens = load_module()


def write_file(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_hardcoded_hex_color_is_reported():
    hits = ui_tokens.scan_text(
        '<div style="color: #8b5cf6">按钮</div>\n',
        "src/App.vue",
    )
    assert len(hits) == 1
    assert hits[0].line_no == 1
    assert "硬编码" in hits[0].reason
    assert "8b5cf6" in hits[0].reason


def test_theme_file_is_skipped(tmp_path):
    write_file(tmp_path, "src/styles/theme.css", ":root { --primary: #8b5cf6; }\n")
    write_file(tmp_path, "src/styles/variables.scss", "$primary: #3b82f6;\n")

    hits, errors, scanned = ui_tokens.scan_project(tmp_path)
    assert errors == []
    assert scanned == 0
    assert hits == []


def test_neutral_black_and_white_are_allowed():
    text = "color: #fff;\nbackground: #ffffff;\nborder-color: #000;\nshadow: #000000;\n"
    hits = ui_tokens.scan_text(text, "src/App.css")
    assert hits == []


def test_comments_are_ignored():
    text = """<template>
  <!-- #8b5cf6 -->
  /* #3b82f6 */
  <div>正常内容</div>
</template>
"""
    hits = ui_tokens.scan_text(text, "src/App.vue")
    assert hits == []


def test_line_comment_is_ignored():
    hits = ui_tokens.scan_text(
        "const color = 'red'; // #8b5cf6\n",
        "src/App.tsx",
    )
    assert hits == []


def test_tailwind_purple_blue_gradient_is_reported():
    hits = ui_tokens.scan_text(
        '<div class="bg-gradient-to-r from-purple-500 to-blue-500"></div>\n',
        "src/App.vue",
    )
    assert len(hits) == 1
    assert "紫蓝渐变" in hits[0].reason


def test_tailwind_blue_purple_gradient_is_reported():
    hits = ui_tokens.scan_text(
        '<div class="bg-gradient-to-r from-blue-500 to-purple-500"></div>\n',
        "src/App.vue",
    )
    assert len(hits) == 1
    assert "紫蓝渐变" in hits[0].reason


def test_linear_gradient_purple_blue_is_reported():
    hits = ui_tokens.scan_text(
        "background: linear-gradient(135deg, #8b5cf6, #3b82f6);\n",
        "src/App.css",
    )
    reasons = "\n".join(hit.reason for hit in hits)
    assert "紫蓝渐变" in reasons


def test_tailwind_same_family_gradients_are_allowed():
    same_family = (
        '<div class="bg-gradient-to-r from-purple-500 to-purple-700"></div>\n',
        '<div class="bg-gradient-to-r from-indigo-500 to-indigo-600"></div>\n',
        '<div class="bg-gradient-to-r from-blue-500 to-blue-700"></div>\n',
    )
    for text in same_family:
        assert ui_tokens.scan_text(text, "src/App.vue") == []


def test_tailwind_cross_family_gradients_are_reported():
    cross_family = (
        '<div class="bg-gradient-to-r from-purple-500 to-blue-500"></div>\n',
        '<div class="bg-gradient-to-r from-purple-500 to-indigo-600"></div>\n',
        '<div class="bg-gradient-to-r from-indigo-500 to-blue-600"></div>\n',
    )
    for text in cross_family:
        hits = ui_tokens.scan_text(text, "src/App.vue")
        assert len(hits) == 1
        assert "紫蓝渐变" in hits[0].reason


def test_nested_rgba_linear_gradient_is_reported():
    hits = ui_tokens.scan_text(
        "background: linear-gradient(135deg, rgba(139, 92, 246, 0.9), #3b82f6);\n",
        "src/App.css",
    )
    reasons = "\n".join(hit.reason for hit in hits)
    assert "紫蓝渐变" in reasons


def test_gray_hex_values_are_allowed():
    text = (
        "color: #666;\n"
        "border-color: #999;\n"
        "background: #ccc;\n"
        "shadow: #f5f5f5;\n"
        "overlay: #11111180;\n"
    )
    assert ui_tokens.scan_text(text, "src/App.css") == []


def test_is_neutral_hex_recognizes_gray_values():
    for value in ("#000", "#fff", "#666", "#999", "#eee", "#11111180"):
        assert ui_tokens.is_neutral_hex(value) is True
    for value in ("#3b82f6", "#ff00aa", "#001", "#102400"):
        assert ui_tokens.is_neutral_hex(value) is False


def test_html_text_numbers_are_not_treated_as_colors():
    text = "<span>#001</span><td>#102400</td>\n"
    assert ui_tokens.scan_text(text, "src/App.html") == []


def test_multiline_html_text_number_is_not_treated_as_color():
    text = "<td>\n  #102400\n</td>\n"
    assert ui_tokens.scan_text(text, "src/App.html") == []


def test_hex_colors_in_attributes_and_style_blocks_are_reported():
    cases = (
        '<div style="color: #3b82f6">按钮</div>\n',
        '<div class="bg-[#3b82f6]">按钮</div>\n',
        '<svg fill="#ff00aa"></svg>\n',
        "<style>a{color:#3b82f6}</style>\n",
        "<style>\na{color:#3b82f6}\n</style>\n",
    )
    for text in cases:
        hits = ui_tokens.scan_text(text, "src/App.html")
        assert len(hits) == 1
        assert "硬编码" in hits[0].reason


def test_hex_color_in_script_block_is_reported():
    text = "<script>\nexport const brand = '#8b5cf6';\n</script>\n"
    hits = ui_tokens.scan_text(text, "src/App.vue")
    assert len(hits) == 1
    assert "8b5cf6" in hits[0].reason


def test_hex_color_in_plain_tsx_code_is_reported():
    hits = ui_tokens.scan_text(
        "export const brand = '#8b5cf6';\n",
        "src/brand.tsx",
    )
    assert len(hits) == 1


def test_comparison_symbols_in_tsx_code_are_not_treated_as_tags():
    hits = ui_tokens.scan_text(
        "const ok = a < b && c > d; const brand = '#8b5cf6';\n",
        "src/App.tsx",
    )
    assert len(hits) == 1


def test_css_variable_is_allowed():
    hits = ui_tokens.scan_text(
        "color: var(--color-accent);\nbackground: var(--surface-1);\n",
        "src/App.css",
    )
    assert hits == []


def test_anchor_fragments_are_ignored():
    text = '<a href="#abc">链接</a>\n<svg><path fill="url(#abc)" /></svg>\n'
    hits = ui_tokens.scan_text(text, "src/App.html")
    assert hits == []


def test_test_files_and_test_directories_are_skipped(tmp_path):
    write_file(tmp_path, "src/App.test.tsx", "const color = '#8b5cf6';\n")
    write_file(tmp_path, "src/App.spec.tsx", "const color = '#8b5cf6';\n")
    write_file(tmp_path, "tests/Demo.vue", '<div style="color: #8b5cf6"></div>\n')
    write_file(tmp_path, "src/__tests__/Demo.vue", '<div style="color: #8b5cf6"></div>\n')

    hits, errors, scanned = ui_tokens.scan_project(tmp_path)
    assert errors == []
    assert scanned == 0
    assert hits == []


def test_plain_business_file_is_scanned(tmp_path):
    write_file(tmp_path, "src/App.vue", '<div style="color: #8b5cf6"></div>\n')

    hits, errors, scanned = ui_tokens.scan_project(tmp_path)
    assert errors == []
    assert scanned == 1
    assert len(hits) == 1
    assert hits[0].relative_path == "src/App.vue"


def test_allow_file_option(tmp_path):
    write_file(tmp_path, "src/brand.tsx", "export const brand = '#8b5cf6';\n")

    assert ui_tokens.main(["--root", str(tmp_path)]) == 1

    code = ui_tokens.main(
        ["--root", str(tmp_path), "--allow-file", "src/brand.tsx"]
    )
    assert code == 0


def test_exclude_option(tmp_path):
    write_file(tmp_path, "src/legacy/Old.vue", '<div style="color: #8b5cf6"></div>\n')

    assert ui_tokens.main(["--root", str(tmp_path)]) == 1

    code = ui_tokens.main(["--root", str(tmp_path), "--exclude", "legacy"])
    assert code == 0


def test_missing_root_returns_one(tmp_path):
    code = ui_tokens.main(["--root", str(tmp_path / "missing")])
    assert code == 1


def test_cli_exit_codes(tmp_path):
    script = SCRIPTS_DIR / "check_ui_tokens.py"

    root = tmp_path / "project"
    write_file(root, "src/App.vue", "<div>正常</div>\n")
    result = subprocess.run(
        [sys.executable, str(script), "--root", str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0
    assert "检查通过" in result.stdout

    write_file(root, "src/Bad.vue", '<div style="color: #8b5cf6"></div>\n')
    result = subprocess.run(
        [sys.executable, str(script), "--root", str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "[违规] src/Bad.vue:1" in result.stdout
