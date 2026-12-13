"""check_v2_meta.py 的单元测试。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "check_v2_meta",
        SCRIPTS_DIR / "check_v2_meta.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


v2_meta = load_module()


def write_file(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def create_skill(
    root: Path,
    name: str = "demo",
    body: str = "# 演示\n\n参考 `templates/plan.md`。\n",
    frontmatter: str | None = None,
    create_template: bool = True,
) -> Path:
    header = frontmatter or (
        "---\n"
        f"name: {name}\n"
        "description: 演示技能\n"
        "allowed-tools: Read, Grep\n"
        "---\n"
    )
    path = write_file(root, f"skills/{name}/SKILL.md", header + body)
    if create_template:
        write_file(root, f"skills/{name}/templates/plan.md", "# 模板\n")
    return path


def test_default_root_is_v2_directory():
    args = v2_meta.build_parser().parse_args([])
    root = Path(args.root)
    assert root == Path(v2_meta.__file__).resolve().parents[1]
    assert (root / "skills").is_dir()


def test_valid_skill_passes(tmp_path):
    create_skill(tmp_path)
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors
    assert result.checked_skills == 1


def test_internal_reference_is_checked(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n参考 `references/rules.md`，运行 `scripts/tool.py`。\n",
        create_template=False,
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "references/rules.md" in joined
    assert "scripts/tool.py" in joined
    assert "引用的文件不存在" in joined

    write_file(tmp_path, "skills/demo/references/rules.md", "# 规则\n")
    write_file(tmp_path, "skills/demo/scripts/tool.py", "# 工具\n")
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_cross_skill_parent_reference_is_blocked(tmp_path):
    create_skill(
        tmp_path,
        name="other",
        body="# 其他技能\n",
        create_template=False,
    )
    write_file(tmp_path, "skills/_shared/rules.md", "# 公共规则\n")
    write_file(tmp_path, "skills/other/foo.md", "# 其他文件\n")

    create_skill(
        tmp_path,
        body="# 演示\n\n参考 `../_shared/rules.md`。\n",
        create_template=False,
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "自包含" in joined
    assert "../_shared/rules.md" in joined

    create_skill(
        tmp_path,
        body="# 演示\n\n参考 `../other/foo.md`。\n",
        create_template=False,
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "自包含" in joined
    assert "../other/foo.md" in joined


def test_shared_reference_without_parent_prefix_fails(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n参考 `_shared/worker-rules.md`。\n",
    )
    write_file(tmp_path, "skills/_shared/worker-rules.md", "# 公共规则\n")
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "_shared/worker-rules.md" in joined
    assert "自包含" in joined


def test_python_script_reference_is_checked(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n运行 `scripts/check_terms.py`。\n",
    )
    write_file(tmp_path, "skills/demo/scripts/check_terms.py", "# 脚本\n")
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_hooks_reference_missing_fails(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n接入 `hooks/high-risk-guard.py`。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "hooks/high-risk-guard.py" in "\n".join(result.errors)


def test_placeholder_reference_is_skipped(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n参考 `templates/{name}.md` 和 `scripts/<脚本>.py`。\n",
        create_template=False,
    )
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_link_style_python_reference_is_checked(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n[脚本](scripts/missing.py)\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "scripts/missing.py" in "\n".join(result.errors)


def test_missing_template_fails(tmp_path):
    create_skill(tmp_path, create_template=False)
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "templates/plan.md" in "\n".join(result.errors)


def test_missing_required_field_fails(tmp_path):
    create_skill(
        tmp_path,
        frontmatter=(
            "---\n"
            "name: demo\n"
            "allowed-tools: Read\n"
            "---\n"
        ),
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "description" in "\n".join(result.errors)


def test_empty_allowed_tools_fails(tmp_path):
    create_skill(
        tmp_path,
        frontmatter=(
            "---\n"
            "name: demo\n"
            "description: 演示\n"
            "allowed-tools:\n"
            "---\n"
        ),
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "allowed-tools" in "\n".join(result.errors)


def test_name_must_match_directory(tmp_path):
    create_skill(
        tmp_path,
        name="demo",
        frontmatter=(
            "---\n"
            "name: other\n"
            "description: 演示\n"
            "allowed-tools: Read\n"
            "---\n"
        ),
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "与目录名" in "\n".join(result.errors)


def test_missing_frontmatter_fails(tmp_path):
    write_file(
        tmp_path,
        "skills/demo/SKILL.md",
        "# 没有 frontmatter\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "缺少 YAML frontmatter" in "\n".join(result.errors)


def test_invalid_yaml_fails(tmp_path):
    write_file(
        tmp_path,
        "skills/demo/SKILL.md",
        "---\nname: [demo\n---\n# 正文\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "YAML frontmatter 解析失败" in "\n".join(result.errors)


def test_banned_word_in_readme_fails(tmp_path):
    create_skill(tmp_path)
    write_file(tmp_path, "README.md", "# 说明\n\n这个流程已经落盘。\n")
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "README.md:3" in joined
    assert "落盘" in joined


def test_banned_word_in_skill_body_fails(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n所有结果直接落盘。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "落盘" in "\n".join(result.errors)


def test_ke_lid_du_is_banned(tmp_path):
    create_skill(tmp_path)
    write_file(tmp_path, "README.md", "# 说明\n\n这个描述颗粒度太粗。\n")
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "颗粒度" in "\n".join(result.errors)


def test_reverse_example_line_is_exempt(tmp_path):
    create_skill(tmp_path)
    write_file(
        tmp_path,
        "README.md",
        "# 说明\n\n"
        "- 严禁使用「落盘」这种说法。\n"
        "- 不要用「收口」描述进度。\n"
        "- 不写「打穿」这类黑话。\n"
        "- 违禁词包括：落盘。\n"
        "- 违禁词包括：收口。\n"
        "- 违禁词包括：打穿。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_buxuyao_is_not_an_exemption(tmp_path):
    create_skill(tmp_path)
    write_file(
        tmp_path,
        "README.md",
        "# 说明\n\n不用担心，已经落盘了。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "落盘" in "\n".join(result.errors)


def test_prohibition_word_without_quotes_still_fails(tmp_path):
    create_skill(tmp_path)
    write_file(
        tmp_path,
        "README.md",
        "# 说明\n\n严禁在这个流程里落盘。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed


def test_banned_word_in_adapter_fails(tmp_path):
    create_skill(tmp_path)
    write_file(
        tmp_path,
        "adapters/claude.md",
        "# 适配说明\n\n这里需要收口。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "adapters/claude.md:3" in "\n".join(result.errors)


def test_banned_word_in_docs_adapter_fails(tmp_path):
    create_skill(tmp_path)
    write_file(
        tmp_path,
        "docs/adapters/claude.md",
        "# 适配说明\n\n这里需要收口。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "docs/adapters/claude.md:3" in "\n".join(result.errors)


def test_utility_skill_checks_frontmatter_only(tmp_path):
    write_file(
        tmp_path,
        "skills/wordmirror/SKILL.md",
        "---\n"
        "name: wordmirror\n"
        "description: 独立工具演示\n"
        "allowed-tools: Read\n"
        "---\n"
        "# 演示\n\n历史文档里写了落盘，还引用了 `templates/missing.md`。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors

    write_file(
        tmp_path,
        "skills/wordmirror/SKILL.md",
        "---\n"
        "name: 别的名字\n"
        "description: 演示\n"
        "allowed-tools: Read\n"
        "---\n"
        "# 正文\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "与目录名" in joined
    assert "落盘" not in joined


def test_missing_skills_directory_fails(tmp_path):
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "找不到技能目录" in "\n".join(result.errors)


def test_shared_directory_without_skill_file_is_ignored(tmp_path):
    write_file(tmp_path, "skills/_shared/rules.md", "# 公共规则\n")
    create_skill(tmp_path)
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_link_style_reference_is_checked(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n[模板](templates/missing.md)\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "templates/missing.md" in "\n".join(result.errors)


def test_link_with_title_is_checked(tmp_path):
    create_skill(
        tmp_path,
        body='# 演示\n\n[模板](templates/plan.md "模板说明")\n',
    )
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_cli_exit_codes(tmp_path):
    create_skill(tmp_path)
    script = SCRIPTS_DIR / "check_v2_meta.py"

    result = subprocess.run(
        [sys.executable, str(script), str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0
    assert "检查通过" in result.stdout

    write_file(tmp_path, "README.md", "# 说明\n\n这里收口一下。\n")
    result = subprocess.run(
        [sys.executable, str(script), str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "README.md:3" in result.stdout


def test_real_repo_passes_meta_check():
    repo_root = Path(__file__).resolve().parents[1]
    result = v2_meta.check_v2(repo_root)
    assert not result.failed, result.errors


def test_spec_brief_design_template_has_core_sections():
    repo_root = Path(__file__).resolve().parents[1]
    design_path = repo_root / "skills" / "spec-brief" / "templates" / "DESIGN.md"
    assert design_path.exists()

    text = design_path.read_text(encoding="utf-8")
    for keyword in (
        "系统边界与模块交互",
        "数据模型",
        "状态机",
        "权限矩阵",
        "接口与错误码",
        "并发、事务与容错",
        "审计日志",
    ):
        assert keyword in text


def test_ui_design_skill_and_templates_exist():
    repo_root = Path(__file__).resolve().parents[1]
    skill_dir = repo_root / "skills" / "ui-design"
    design_path = skill_dir / "templates" / "UI-DESIGN.md"
    preview_path = skill_dir / "templates" / "ui-preview.html"

    for path in (skill_dir / "SKILL.md", design_path, preview_path):
        assert path.exists(), f"缺少文件：{path}"

    design_text = design_path.read_text(encoding="utf-8")
    for keyword in (
        "风格方向与设计来源",
        "视觉变量",
        "明确禁止项",
        "电脑手机屏幕适配",
        "5 种页面状态",
        "前端公共基础组件",
    ):
        assert keyword in design_text

    preview_text = preview_path.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in preview_text
    assert ":root" in preview_text


def test_plugin_manifest_lists_core_skills():
    import json

    repo_root = Path(__file__).resolve().parents[1]
    plugin_path = repo_root / ".claude-plugin" / "plugin.json"
    marketplace_path = repo_root / ".claude-plugin" / "marketplace.json"

    plugin = json.loads(plugin_path.read_text(encoding="utf-8"))
    marketplace = json.loads(marketplace_path.read_text(encoding="utf-8"))
    assert marketplace["plugins"]

    skills = plugin["skills"]
    assert "./skills/ui-design" in skills
    for relative in skills:
        assert (repo_root / relative / "SKILL.md").exists(), f"缺少技能说明：{relative}"


def test_html_template_reference_is_checked(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n参考 `templates/ui-preview.html`。\n",
    )
    write_file(
        tmp_path,
        "skills/demo/templates/ui-preview.html",
        "<!DOCTYPE html>\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_missing_html_template_reference_fails(tmp_path):
    create_skill(
        tmp_path,
        body="# 演示\n\n参考 `templates/ui-preview.html`。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "templates/ui-preview.html" in "\n".join(result.errors)


def test_parse_simple_yaml_reads_folded_block_scalar():
    meta = v2_meta.parse_simple_yaml(
        "name: demo\n"
        "description: >\n"
        "  第一行说明\n"
        "  第二行说明\n"
        "allowed-tools: Read, Grep\n"
    )
    assert meta["description"] == "第一行说明 第二行说明"
    assert meta["allowed-tools"] == "Read, Grep"


def test_parse_simple_yaml_reads_literal_block_scalar():
    meta = v2_meta.parse_simple_yaml(
        "name: demo\n"
        "description: |-\n"
        "  第一行说明\n"
        "  第二行说明\n"
        "allowed-tools:\n"
        "  - Read\n"
        "  - Grep\n"
    )
    assert meta["description"] == "第一行说明\n第二行说明"
    assert meta["allowed-tools"] == ["Read", "Grep"]


def test_banned_word_in_prompt_setup_guide_fails(tmp_path):
    create_skill(tmp_path)
    write_file(
        tmp_path,
        "prompt/setup-blue-skillhub.md",
        "# 安装说明\n\n这里再收口一下。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "prompt/setup-blue-skillhub.md:3" in "\n".join(result.errors)


def test_banned_word_in_examples_fails(tmp_path):
    create_skill(tmp_path)
    write_file(
        tmp_path,
        "examples/demo/SPEC.md",
        "# 示例规格\n\n整个流程要闭环。\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "examples/demo/SPEC.md:3" in "\n".join(result.errors)


def test_markdown_files_to_check_includes_prompt_and_examples(tmp_path):
    create_skill(tmp_path)
    write_file(tmp_path, "prompt/setup-blue-skillhub.md", "# 说明\n")
    write_file(tmp_path, "examples/demo/WAVES.md", "# 波次\n")

    files = v2_meta.markdown_files_to_check(tmp_path)
    names = {path.relative_to(tmp_path).as_posix() for path in files}
    assert "prompt/setup-blue-skillhub.md" in names
    assert "examples/demo/WAVES.md" in names


def test_core_skill_over_line_limit_fails(tmp_path):
    body = "# 演示\n" + "\n".join(f"第 {index} 行说明" for index in range(200)) + "\n"
    create_skill(tmp_path, body=body)
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "行数" in "\n".join(result.errors)


def test_core_skill_over_char_limit_fails(tmp_path):
    body = "# 演示\n\n" + "说明" * 3000 + "\n"
    create_skill(tmp_path, body=body)
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    assert "字符" in "\n".join(result.errors)


def test_shared_rule_over_limit_fails(tmp_path):
    create_skill(tmp_path)
    rules = "# 公共规则\n" + "\n".join(f"- 规则 {index}" for index in range(30)) + "\n"
    write_file(tmp_path, "shared/rules.md", rules)
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "shared/rules.md" in joined
    assert "行数" in joined


def test_utility_skill_is_exempt_from_size_limit(tmp_path):
    body = "\n".join(f"第 {index} 行说明" for index in range(250)) + "\n"
    write_file(
        tmp_path,
        "skills/whydump/SKILL.md",
        "---\n"
        "name: whydump\n"
        "description: 独立工具演示\n"
        "allowed-tools: Read\n"
        "---\n" + body,
    )
    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors


def test_evolve_skills_and_manifest_registered():
    import json

    repo_root = Path(__file__).resolve().parents[1]
    skill_path = repo_root / "skills" / "evolve-skills" / "SKILL.md"
    template_path = (
        repo_root / "skills" / "evolve-skills" / "templates" / "EVOLVE-PLAN.md"
    )
    lesson_path = (
        repo_root / "skills" / "evolve-skills" / "scripts" / "log_lesson.py"
    )

    for path in (skill_path, template_path, lesson_path):
        assert path.exists(), f"缺少文件：{path}"

    assert "disable-model-invocation: true" in skill_path.read_text(encoding="utf-8")

    plugin = json.loads(
        (repo_root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    assert "./skills/evolve-skills" in plugin["skills"]
    assert not (repo_root / "skills" / "_shared").exists()


def test_wish_100x_skill_and_manifest_registered():
    import json

    repo_root = Path(__file__).resolve().parents[1]
    skill_path = repo_root / "skills" / "wish-100x" / "SKILL.md"
    vocab_path = (
        repo_root / "skills" / "wish-100x" / "references" / "lens-and-vocab.md"
    )
    readme_path = repo_root / "skills" / "wish-100x" / "README.md"

    for path in (skill_path, vocab_path, readme_path):
        assert path.exists(), f"缺少文件：{path}"

    plugin = json.loads(
        (repo_root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    assert "./skills/wish-100x" in plugin["skills"]
    assert "wish-100x" in (repo_root / "README.md").read_text(encoding="utf-8")
    assert ".claude-plugin/plugin.json" in (
        repo_root / "prompt" / "setup-blue-skillhub.md"
    ).read_text(encoding="utf-8")


def test_synced_assets_drift_fails_and_sync_fixes(tmp_path):
    for name in (
        "ask-blue",
        "spec-brief",
        "ui-design",
        "wave-dispatch",
        "verify-adversarial",
        "impact-guard",
        "evolve-skills",
    ):
        create_skill(
            tmp_path,
            name=name,
            body="# 演示\n",
            create_template=False,
        )

    write_file(tmp_path, "shared/rules.md", "# 公共规则\n\n- 规则一\n")
    write_file(tmp_path, "shared/worker-rules.md", "# 协作规则\n")
    write_file(tmp_path, "shared/brain-rules.md", "# 主控规则\n")
    write_file(tmp_path, "shared/scripts/check_ui_tokens.py", "# 脚本\n")

    # 副本还没生成时，检查必须失败并提示运行同步脚本。
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "缺少共享文件副本" in joined
    assert "sync_shared_assets.py" in joined

    # 运行同步后副本齐全，检查通过。
    sync_module = v2_meta.load_sync_module()
    assert sync_module is not None
    updated, unchanged = sync_module.sync_assets(tmp_path)
    assert updated == 12
    assert unchanged == 0

    result = v2_meta.check_v2(tmp_path)
    assert not result.failed, result.errors

    # 手改任意技能内的副本，会立刻被当成与真源漂移抓出来。
    write_file(
        tmp_path,
        "skills/ui-design/references/rules.md",
        "# 被改坏的规则\n",
    )
    result = v2_meta.check_v2(tmp_path)
    assert result.failed
    joined = "\n".join(result.errors)
    assert "skills/ui-design/references/rules.md" in joined
    assert "不一致" in joined
    assert "sync_shared_assets.py" in joined
