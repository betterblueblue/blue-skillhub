"""check_scope_drift.py 的单元测试。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "wave-dispatch" / "scripts"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "check_scope_drift",
        SCRIPTS_DIR / "check_scope_drift.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


scope_drift = load_module()


SPEC_TEXT = """# 示例规格

## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C01 | 用户登录 | 保留 | 原版 | 本期要做 |
| C03 | 实时协作 | 推迟 | 原版 | 下一期再做 |
| C04 | 第三方支付 | 放弃 | 原版 | 不再支持 |
| C05 | 报表导出 | 推迟 | 新需求 | 稍后实现 |
"""


def write_files(tmp_path: Path, waves_text: str, spec_text: str = SPEC_TEXT):
    spec = tmp_path / "SPEC.md"
    spec.write_text(spec_text, encoding="utf-8")
    waves = tmp_path / "WAVES.md"
    waves.write_text(waves_text, encoding="utf-8")
    return spec, waves


def find(tmp_path, waves_text: str, spec_text: str = SPEC_TEXT):
    spec, waves = write_files(tmp_path, waves_text, spec_text)
    capabilities = scope_drift.capabilities_from_spec(spec)
    tasks = scope_drift.parse_tasks(waves.read_text(encoding="utf-8"))
    return scope_drift.find_drift(capabilities, tasks)


def test_capabilities_from_spec_keeps_only_deferred_or_dropped(tmp_path):
    spec, _ = write_files(tmp_path, "## Wave 1\n")
    capabilities = scope_drift.capabilities_from_spec(spec)
    assert [item.number for item in capabilities] == ["C03", "C04", "C05"]
    assert capabilities[0].decision == "推迟"
    assert capabilities[1].decision == "放弃"


def test_clean_waves_pass(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 用户登录

- 实现 C01 的登录页面。
""",
    )
    assert findings == []


def test_capability_number_drift_is_reported(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 协作页面

- 实现 C03 的实时编辑。
""",
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C03"
    assert "能力编号" in findings[0].matched_by


def test_capability_name_in_title_is_reported(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 一起做实时协作

- 先搭页面骨架。
""",
    )
    assert len(findings) == 1
    assert "能力名" in findings[0].matched_by
    assert findings[0].line_no == 3


def test_capability_name_in_body_is_reported(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 先搭页面

- 本波次实现实时协作编辑。
""",
    )
    assert len(findings) == 1
    assert "能力名" in findings[0].matched_by


def test_c030_does_not_match_c03(tmp_path):
    assert (
        find(
            tmp_path,
            """## Wave 1

### T1: 兼容层

- 适配 C030 旧接口。
""",
        )
        == []
    )


def test_c03a_does_not_match_c03(tmp_path):
    assert (
        find(
            tmp_path,
            """## Wave 1

### T1: 兼容层

- 适配 C03A 变体编号。
""",
        )
        == []
    )


def test_negation_before_term_in_same_clause_exempts(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 本波次不做 C03。
- 这次不要做 C04。
- 暂不实现实时协作。
- 明确排除 C04 第三方支付。
""",
    )
    assert findings == []


def test_negation_after_term_does_not_exempt(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 实时协作暂不实现。
""",
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C03"


def test_negation_in_other_clause_does_not_exempt(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 不做登录，但要实现 C03。
""",
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C03"


def test_positive_line_with_baohan_still_fails(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 本波次包含 C03 的实现。
""",
    )
    assert len(findings) == 1


def test_wuxu_is_not_treated_as_negation(tmp_path):
    spec_text = """## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C06 | 登录 | 放弃 | 原版 | 不做了 |
"""
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 样式调整

- 实现 C06（无需登录）。
""",
        spec_text,
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C06"


def test_one_character_chinese_name_is_not_matched(tmp_path):
    spec_text = """## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C07 | 组 | 放弃 | 原版 | 不做了 |
"""
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 页面整理

- 整理组件目录。
""",
        spec_text,
    )
    assert findings == []


def test_two_character_chinese_name_is_matched(tmp_path):
    spec_text = """## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C06 | 登录 | 放弃 | 原版 | 不做了 |
"""
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 样式调整

- 重做登录页样式。
""",
        spec_text,
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C06"


def test_short_latin_name_is_not_matched(tmp_path):
    spec_text = """## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C08 | API | 放弃 | 原版 | 不做了 |
"""
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 接口层

- 调整 API 封装。
""",
        spec_text,
    )
    assert findings == []


def test_latin_name_uses_word_boundary(tmp_path):
    spec_text = """## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C09 | LDAP | 放弃 | 原版 | 不做了 |
"""
    no_hit = find(
        tmp_path,
        """## Wave 1

### T1: 接口层

- 适配 LDAPS 网关。
""",
        spec_text,
    )
    assert no_hit == []

    hit = find(
        tmp_path,
        """## Wave 1

### T1: 接口层

- 接入 LDAP 目录。
""",
        spec_text,
    )
    assert len(hit) == 1


def test_missing_capability_section_is_an_error(tmp_path):
    spec = tmp_path / "SPEC.md"
    spec.write_text("# 没有能力取舍\n", encoding="utf-8")
    try:
        scope_drift.capabilities_from_spec(spec)
    except ValueError as exc:
        assert "能力取舍" in str(exc)
    else:
        raise AssertionError("缺少能力取舍小节时应该报错")


def test_cli_exit_codes(tmp_path):
    script = SCRIPTS_DIR / "check_scope_drift.py"

    pass_dir = tmp_path / "pass"
    pass_dir.mkdir()
    spec, waves = write_files(
        pass_dir,
        """## Wave 1

### T1: 用户登录

- 实现 C01。
""",
    )
    result = subprocess.run(
        [sys.executable, str(script), "--spec", str(spec), "--waves", str(waves)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0

    fail_dir = tmp_path / "fail"
    fail_dir.mkdir()
    spec, waves = write_files(
        fail_dir,
        """## Wave 1

### T1: 协作

- 实现 C03。
""",
    )
    result = subprocess.run(
        [sys.executable, str(script), "--spec", str(spec), "--waves", str(waves)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "C03" in result.stdout


def test_positional_arguments_are_supported(tmp_path):
    spec, waves = write_files(
        tmp_path,
        """## Wave 1

### T1: 用户登录

- 实现 C01。
""",
    )
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "check_scope_drift.py"),
            str(spec),
            str(waves),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0


def test_bracket_remark_after_negation_keeps_scope(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 不包含 C03（实时协作）。
- 本波次不涉及 C04（第三方支付）。
""",
    )
    assert findings == []


def test_negation_inside_bracket_does_not_reach_number_before_it(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 实现 C03（无需登录）。
""",
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C03"


def test_wei_word_is_treated_as_negation(tmp_path):
    spec_text = """## 能力取舍

| 编号 | 能力 | 决策 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| C06 | 登录 | 放弃 | 原版 | 不做了 |
"""
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 验收说明

- 验收标准：未登录用户返回 401。
""",
        spec_text,
    )
    assert findings == []


def test_future_word_is_not_treated_as_negation(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 后续规划

- 未来计划接入 C03 实时协作。
""",
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C03"


def test_free_version_word_is_not_treated_as_negation(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 版本说明

- 免费版开放实时协作功能。
""",
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C03"


def test_compound_negative_words_are_recognized(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 未支持 C03。
- 免去 C04 的接入。
- 未开放 C05。
""",
    )
    assert findings == []


def test_more_negative_words_are_recognized(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 暂不做 C03。
- 移除 C04。
- 砍掉 C05。
""",
    )
    assert findings == []


def test_positive_arrangement_after_bracket_is_still_caught(tmp_path):
    findings = find(
        tmp_path,
        """## Wave 1

### T1: 范围说明

- 不包含 C03（实时协作），下一波再实现实时协作。
""",
    )
    assert len(findings) == 1
    assert findings[0].capability.number == "C03"
