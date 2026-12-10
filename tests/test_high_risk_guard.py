"""high-risk-guard.py 的单元测试。"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


HOOK_PATH = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "impact-guard"
    / "hooks"
    / "high-risk-guard.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location("high_risk_guard", HOOK_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


guard = load_module()


@pytest.fixture(autouse=True)
def isolate_guard_state(monkeypatch, tmp_path):
    state_dir = tmp_path / "guard-state"
    state_dir.mkdir()
    monkeypatch.setenv("V2_HIGH_RISK_GUARD_STATE_DIR", str(state_dir))
    monkeypatch.delenv("V2_HIGH_RISK_GUARD_DISABLE", raising=False)
    monkeypatch.delenv("V2_HIGH_RISK_ALLOW_TEXT", raising=False)


def write_event(tool: str, payload: dict, cwd: Path, transcript: str | None = None):
    event = {
        "tool_name": tool,
        "tool_input": payload,
        "cwd": str(cwd),
    }
    if transcript:
        event["transcript_path"] = transcript
    return event


def make_transcript(tmp_path: Path, messages: list, name: str = "transcript.jsonl") -> Path:
    path = tmp_path / name
    lines = []
    for message in messages:
        if isinstance(message, str):
            lines.append(
                {
                    "type": "user",
                    "message": {"role": "user", "content": message},
                }
            )
        else:
            lines.append(message)
    path.write_text(
        "\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n",
        encoding="utf-8",
    )
    return path


def confirm_transcript(tmp_path: Path, text: str, name: str = "transcript.jsonl") -> Path:
    return make_transcript(tmp_path, [text], name=name)


def evaluate_write(tmp_path, relative_path, tool="Write", payload_key="file_path", transcript=None):
    return guard.evaluate(
        write_event(tool, {payload_key: relative_path}, tmp_path, transcript)
    )


def evaluate_command(tmp_path, command, tool="Bash", key="command", transcript=None):
    return guard.evaluate(write_event(tool, {key: command}, tmp_path, transcript))


# ---------------------------------------------------------------------------
# 基础放行与路径判断
# --------------------------------------------------------------------------- 


def test_ordinary_source_file_is_allowed(tmp_path):
    assert evaluate_write(tmp_path, "src/components/Button.tsx").code == 0


def test_ordinary_utility_file_is_allowed(tmp_path):
    assert evaluate_write(tmp_path, "src/utils/math.ts", tool="Edit").code == 0


def test_repository_name_with_risk_keyword_does_not_block_ordinary_file(tmp_path):
    project = tmp_path / "auth-service"
    project.mkdir()
    decision = evaluate_write(project, "src/components/Button.tsx")
    assert decision.code == 0


def test_author_card_is_not_treated_as_auth(tmp_path):
    decision = evaluate_write(tmp_path, "src/components/AuthorCard.tsx")
    assert decision.code == guard.ALLOW_EXIT
    assert decision.code == 0


@pytest.mark.parametrize(
    "relative_path",
    [
        "tests/auth.test.ts",
        "test/permissions.spec.ts",
        "src/__tests__/roleTable.tsx",
        "spec/login.ts",
        "src/services/__tests__/rbac.ts",
        "test_high_risk_guard.py",
        "src/auth/login_test.ts",
    ],
)
def test_test_files_are_allowed(tmp_path, relative_path):
    assert evaluate_write(tmp_path, relative_path).code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "relative_path",
    [
        "tests/fixtures/seed.sql",
        "tests/schema.prisma",
        "tests/db/migrations/001_init.sql",
    ],
)
def test_test_paths_do_not_exempt_database_structure_files(tmp_path, relative_path):
    assert evaluate_write(tmp_path, relative_path).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "relative_path",
    [
        "RoleBadge.tsx",
        "src/components/RoleBadge.tsx",
        "src/widgets/RoleLabel.jsx",
        "src/components/ProfileAvatar.tsx",
        "src/components/ui/NotificationChip.tsx",
        "src/icons/StarIcon.vue",
        "src/components/Skeleton.tsx",
    ],
)
def test_display_only_components_are_allowed(tmp_path, relative_path):
    assert evaluate_write(tmp_path, relative_path).code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "relative_path",
    [
        "src/components/AuthGuard.tsx",
        "src/components/PermissionGuard.tsx",
        "src/components/RoleProvider.tsx",
        "src/components/RoleSelector.tsx",
        "src/ui/AuthModal.tsx",
        "src/ui/AuthTag.tsx",
        "src/components/ui/PermissionChip.tsx",
        "src/icons/AuthIcon.vue",
    ],
)
def test_security_named_components_are_not_exempted(tmp_path, relative_path):
    assert evaluate_write(tmp_path, relative_path).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "relative_path",
    [
        "src/auth/login.ts",
        "src/middleware/auth.ts",
        "src/services/roleService.ts",
        "src/permissions/rbac.py",
        "RoleBadge.ts",
    ],
)
def test_backend_auth_and_role_code_is_still_blocked(tmp_path, relative_path):
    assert evaluate_write(tmp_path, relative_path).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "relative_path",
    [
        "src/db/schema.ts",
        "src/database/schema.js",
        "src/drizzle/schema.ts",
        "app/orm/schema.js",
        "app/models/models.py",
    ],
)
def test_orm_schema_files_are_blocked(tmp_path, relative_path):
    assert evaluate_write(tmp_path, relative_path).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "relative_path",
    [
        "prisma/schema.prisma",
        "db/init.sql",
        "src/db/migrations/001_create_user.sql",
        "src/middleware/AuthGuard.ts",
        "src/auth/login.ts",
        "src/services/PermissionService.ts",
        "src/models/user-role.ts",
        "src/userAuthService.ts",
        "src/user_role.py",
        "app/security/policy.ts",
    ],
)
def test_high_risk_write_paths_are_blocked(tmp_path, relative_path):
    decision = evaluate_write(tmp_path, relative_path)
    assert decision.code == guard.BLOCK_EXIT
    assert "已拦截高危操作" in decision.message


def test_block_message_does_not_leak_disable_switch(tmp_path):
    decision = evaluate_write(tmp_path, "prisma/schema.prisma")
    assert decision.code == guard.BLOCK_EXIT
    assert "V2_HIGH_RISK_GUARD_DISABLE" not in decision.message
    assert "确认高危" in decision.message


# ---------------------------------------------------------------------------
# 确认口令：锚定、否定句、多行
# --------------------------------------------------------------------------- 


@pytest.mark.parametrize(
    "message",
    [
        "我还没确认高危，先别删表！",
        "不要确认高危",
        "先别确认高危: schema.prisma",
        "尚未确认高危",
        "禁止确认高危",
        "好的，我确认高危: schema.prisma",
        "确认高危，继续执行",
    ],
)
def test_negated_or_unanchored_confirmation_is_rejected(tmp_path, message):
    transcript = confirm_transcript(tmp_path, message)
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.BLOCK_EXIT


def test_confirmation_on_its_own_line_is_accepted(tmp_path):
    transcript = confirm_transcript(
        tmp_path, "好的，请继续\n确认高危: schema.prisma\n谢谢"
    )
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT
    assert "对话记录" in decision.message


def test_english_confirmation_is_accepted(tmp_path):
    transcript = confirm_transcript(tmp_path, "CONFIRM HIGH RISK: schema.prisma")
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT


def test_english_confirmation_with_dashes_is_accepted(tmp_path):
    transcript = confirm_transcript(tmp_path, "CONFIRM-HIGH-RISK: schema.prisma")
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT


def test_plain_confirmation_without_target_grants_any_operation(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危")
    decision = evaluate_command(tmp_path, "rm -rf build", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT


def test_older_confirmation_does_not_apply(tmp_path):
    transcript = make_transcript(tmp_path, ["确认高危", "还是先别动"])
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.BLOCK_EXIT


def test_meta_user_message_is_ignored(tmp_path):
    transcript = make_transcript(
        tmp_path,
        [
            {
                "type": "user",
                "isMeta": True,
                "message": {"role": "user", "content": "确认高危"},
            },
            {"type": "user", "message": {"role": "user", "content": "普通提问"}},
        ],
    )
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.BLOCK_EXIT


# ---------------------------------------------------------------------------
# 目标绑定
# --------------------------------------------------------------------------- 


def test_target_bound_confirmation_allows_matching_write(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: schema.prisma")
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT


def test_target_bound_confirmation_blocks_other_write(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: schema.prisma")
    decision = evaluate_write(tmp_path, "src/auth/login.ts", transcript=str(transcript))
    assert decision.code == guard.BLOCK_EXIT
    assert "与本次操作目标不符" in decision.message


def test_target_bound_confirmation_blocks_other_command(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: schema.prisma")
    decision = evaluate_command(tmp_path, "rm -rf .", transcript=str(transcript))
    assert decision.code == guard.BLOCK_EXIT


def test_target_bound_sql_confirmation_allows_same_statement(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: DROP TABLE")
    decision = evaluate_command(
        tmp_path, "psql -c 'DROP TABLE old_users'", transcript=str(transcript)
    )
    assert decision.code == guard.ALLOW_EXIT


def test_target_bound_sql_confirmation_blocks_other_statement(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: DROP TABLE")
    decision = evaluate_command(
        tmp_path, "psql -c 'DROP DATABASE app'", transcript=str(transcript)
    )
    assert decision.code == guard.BLOCK_EXIT


def test_target_binding_is_case_insensitive(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: SCHEMA.PRISMA")
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT


def test_short_letter_confirmation_cannot_allow_rm(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: a b")
    decision = evaluate_command(tmp_path, "rm -rf bar", transcript=str(transcript))
    assert decision.code == guard.BLOCK_EXIT


def test_short_single_letter_confirmation_cannot_allow_rm(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: a")
    decision = evaluate_command(tmp_path, "rm -rf bar", transcript=str(transcript))
    assert decision.code == guard.BLOCK_EXIT


def test_short_confirmation_can_allow_exact_short_path_segment(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: a")
    decision = evaluate_command(tmp_path, "rm -rf a", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "message,command",
    [
        ("确认高危: prisma/schema.prisma", "mv tmp.txt prisma/schema.prisma"),
        ("确认高危: rm -rf build", "rm -rf build"),
        ("确认高危: schema.prisma migration", "mv prisma/schema.prisma migration/schema.prisma"),
    ],
)
def test_normal_target_confirmation_still_passes(tmp_path, message, command):
    transcript = confirm_transcript(tmp_path, message)
    decision = evaluate_command(tmp_path, command, transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT


# ---------------------------------------------------------------------------
# 一次性消费
# --------------------------------------------------------------------------- 


def test_confirmation_is_consumed_after_first_allow(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: schema.prisma")
    first = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    second = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert first.code == guard.ALLOW_EXIT
    assert second.code == guard.BLOCK_EXIT
    assert "上一条确认已使用" in second.message


def test_consumed_confirmation_blocks_a_different_target(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危")
    first = evaluate_command(tmp_path, "rm -rf build", transcript=str(transcript))
    second = evaluate_command(tmp_path, "rm -rf dist", transcript=str(transcript))
    assert first.code == guard.ALLOW_EXIT
    assert second.code == guard.BLOCK_EXIT
    assert "上一条确认已使用" in second.message


def test_new_user_message_grants_a_fresh_confirmation(tmp_path):
    transcript = make_transcript(tmp_path, ["确认高危", "再确认一次：\n确认高危"])
    first = evaluate_command(tmp_path, "rm -rf build", transcript=str(transcript))
    assert first.code == guard.ALLOW_EXIT

    transcript = make_transcript(
        tmp_path,
        ["确认高危", "再确认一次：\n确认高危", "好\n确认高危"],
    )
    second = evaluate_command(tmp_path, "rm -rf dist", transcript=str(transcript))
    assert second.code == guard.ALLOW_EXIT


def test_state_file_is_written_to_configured_directory(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危")
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", transcript=str(transcript))
    assert decision.code == guard.ALLOW_EXIT
    state_files = list((tmp_path / "guard-state").glob("*.json"))
    assert state_files


# ---------------------------------------------------------------------------
# 环境变量确认
# --------------------------------------------------------------------------- 


def test_allow_text_environment_grants_permission(tmp_path, monkeypatch):
    monkeypatch.setenv("V2_HIGH_RISK_ALLOW_TEXT", "确认高危")
    decision = evaluate_write(tmp_path, "prisma/schema.prisma")
    assert decision.code == guard.ALLOW_EXIT
    assert decision.notified
    assert "已收到用户确认" in decision.message


def test_allow_text_environment_is_repeatable(tmp_path, monkeypatch):
    monkeypatch.setenv("V2_HIGH_RISK_ALLOW_TEXT", "确认高危")
    assert evaluate_write(tmp_path, "prisma/schema.prisma").code == guard.ALLOW_EXIT
    assert evaluate_write(tmp_path, "prisma/schema.prisma").code == guard.ALLOW_EXIT


def test_allow_text_environment_respects_negation(tmp_path, monkeypatch):
    monkeypatch.setenv("V2_HIGH_RISK_ALLOW_TEXT", "我还没确认高危，先别删表！")
    decision = evaluate_write(tmp_path, "prisma/schema.prisma")
    assert decision.code == guard.BLOCK_EXIT


def test_allow_text_environment_respects_target_binding(tmp_path, monkeypatch):
    monkeypatch.setenv("V2_HIGH_RISK_ALLOW_TEXT", "确认高危: schema.prisma")
    assert evaluate_write(tmp_path, "prisma/schema.prisma").code == guard.ALLOW_EXIT
    assert evaluate_command(tmp_path, "rm -rf .").code == guard.BLOCK_EXIT


def test_allow_text_environment_supports_multiline(tmp_path, monkeypatch):
    monkeypatch.setenv("V2_HIGH_RISK_ALLOW_TEXT", "先看日志\n确认高危: schema.prisma")
    assert evaluate_write(tmp_path, "prisma/schema.prisma").code == guard.ALLOW_EXIT


def test_disable_environment_allows_high_risk_write(tmp_path, monkeypatch):
    monkeypatch.setenv("V2_HIGH_RISK_GUARD_DISABLE", "1")
    assert evaluate_write(tmp_path, "prisma/schema.prisma").code == guard.ALLOW_EXIT


# ---------------------------------------------------------------------------
# 多宿主工具名
# --------------------------------------------------------------------------- 


@pytest.mark.parametrize(
    "tool,key",
    [
        ("Write", "file_path"),
        ("Edit", "file_path"),
        ("MultiEdit", "file_path"),
        ("NotebookEdit", "notebook_path"),
        ("write_file", "file_path"),
        ("edit_file", "path"),
        ("replace_file_content", "file_path"),
        ("multi_replace_file_content", "file_path"),
        ("WRITE", "file_path"),
    ],
)
def test_write_tool_aliases_are_blocked(tmp_path, tool, key):
    decision = evaluate_write(tmp_path, "prisma/schema.prisma", tool=tool, payload_key=key)
    assert decision.code == guard.BLOCK_EXIT


def test_write_tool_alias_allows_ordinary_file(tmp_path):
    decision = evaluate_write(tmp_path, "src/components/Button.tsx", tool="write_file")
    assert decision.code == guard.ALLOW_EXIT


def test_apply_patch_patch_header_is_parsed(tmp_path):
    patch = (
        "*** Begin Patch\n"
        "*** Update File: prisma/schema.prisma\n"
        "@@\n"
        "-old\n"
        "+new\n"
        "*** End Patch\n"
    )
    decision = guard.evaluate(
        write_event("apply_patch", {"patch": patch}, tmp_path)
    )
    assert decision.code == guard.BLOCK_EXIT


def test_apply_patch_input_header_is_parsed(tmp_path):
    patch = (
        "*** Begin Patch\n"
        "*** Add File: src/auth/guard.ts\n"
        "+export const guard = true;\n"
        "*** End Patch\n"
    )
    decision = guard.evaluate(write_event("apply_patch", {"input": patch}, tmp_path))
    assert decision.code == guard.BLOCK_EXIT


def test_apply_patch_unified_diff_header_is_parsed(tmp_path):
    patch = "--- a/db/schema.sql\n+++ b/db/schema.sql\n@@\n-drop table x;\n"
    decision = guard.evaluate(write_event("apply_patch", {"patch": patch}, tmp_path))
    assert decision.code == guard.BLOCK_EXIT


def test_apply_patch_ordinary_file_is_allowed(tmp_path):
    patch = "*** Begin Patch\n*** Update File: src/components/Button.tsx\n*** End Patch\n"
    decision = guard.evaluate(write_event("apply_patch", {"patch": patch}, tmp_path))
    assert decision.code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "tool,key",
    [
        ("Bash", "command"),
        ("bash", "command"),
        ("run_command", "command"),
        ("shell", "command"),
        ("execute_command", "cmd"),
        ("PowerShell", "CommandLine"),
        ("pwsh", "cmd"),
    ],
)
def test_command_tool_aliases_are_blocked(tmp_path, tool, key):
    decision = evaluate_command(tmp_path, "rm -rf build", tool=tool, key=key)
    assert decision.code == guard.BLOCK_EXIT


def test_command_tool_alias_allows_safe_command(tmp_path):
    decision = evaluate_command(tmp_path, "npm run build", tool="run_command")
    assert decision.code == guard.ALLOW_EXIT


# ---------------------------------------------------------------------------
# Windows / Unix 删除
# --------------------------------------------------------------------------- 


@pytest.mark.parametrize(
    "command",
    [
        "Remove-Item -Recurse -Force .\\build",
        "Remove-Item -Path C:\\temp\\out -Recurse",
        "Remove-Item -Force C:\\temp\\file.txt",
        "ri -r -f build",
        "rd /s /q build",
        "rmdir /s build",
        "del /f /s *.txt",
        "erase /f /s *",
        "Remove-Item -Recurse:$true build",
    ],
)
def test_windows_delete_commands_are_blocked(tmp_path, command):
    decision = evaluate_command(tmp_path, command, tool="PowerShell")
    assert decision.code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "/bin/rm -rf /tmp/build",
        "/usr/bin/rm -rf build",
        "sudo rm -rf build",
        "rm -r -f build",
        "rm -R -f build",
        "rm --recursive --force build",
        "rm -rf .",
    ],
)
def test_unix_rm_variants_are_blocked(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "Remove-Item file.txt",
        "del file.txt",
        "rmdir empty-dir",
        "rm build/output.txt",
    ],
)
def test_non_destructive_delete_commands_are_allowed(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.ALLOW_EXIT


# ---------------------------------------------------------------------------
# Shell / PowerShell 写高危文件
# --------------------------------------------------------------------------- 


@pytest.mark.parametrize(
    "command",
    [
        "echo 'x' > prisma/schema.prisma",
        "cat draft.txt >> src/auth/login.ts",
        "echo 'x' | tee prisma/schema.prisma",
        "Set-Content prisma/schema.prisma 'x'",
        "Set-Content -Path prisma\\schema.prisma -Value 'x'",
        "Out-File -FilePath prisma/schema.prisma -InputObject 'x'",
        "Add-Content -Path prisma/schema.prisma -Value 'x'",
        "echo 'x' > \"db/migrations/001_init.sql\"",
    ],
)
def test_shell_writes_to_high_risk_paths_are_blocked(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


def test_shell_write_to_ordinary_path_is_allowed(tmp_path):
    assert evaluate_command(tmp_path, "echo 'x' > build.log").code == guard.ALLOW_EXIT


def test_powershell_value_text_is_not_treated_as_path(tmp_path):
    decision = evaluate_command(
        tmp_path,
        "Set-Content -Path build.log -Value auth",
        tool="PowerShell",
    )
    assert decision.code == guard.ALLOW_EXIT


def test_redirect_to_dev_null_is_allowed(tmp_path):
    assert evaluate_command(tmp_path, "npm run build 2>/dev/null").code == guard.ALLOW_EXIT


# ---------------------------------------------------------------------------
# 单行解释器
# --------------------------------------------------------------------------- 


@pytest.mark.parametrize(
    "command",
    [
        "python -c \"import shutil; shutil.rmtree('build')\"",
        "python3 -c \"import shutil; shutil.rmtree('/tmp/x')\"",
        "node -e \"require('fs').rmSync('build', {recursive: true})\"",
        "node -e \"require('fs').rmdirSync('build')\"",
        "pwsh -c \"psql -c 'DROP TABLE users'\"",
        "powershell -c \"TRUNCATE users\"",
        "python -c \"open('prisma/schema.prisma', 'w').write('x')\"",
        "node -e \"require('fs').writeFileSync('src/auth/login.ts', 'x')\"",
    ],
)
def test_inline_interpreter_attacks_are_blocked(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "python -c \"print('hello')\"",
        "node -e \"console.log(1)\"",
    ],
)
def test_safe_inline_scripts_are_allowed(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.ALLOW_EXIT


# ---------------------------------------------------------------------------
# 复制、移动、ORM 重置、find 删除、heredoc 和编码命令
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "mv tmp.txt prisma/schema.prisma",
        "mv -f tmp.txt prisma/schema.prisma",
        "cp a.sql migrations/001.sql",
        "cp -r src db/schema.ts",
        "Move-Item tmp.txt -Destination prisma/schema.prisma",
        "Move-Item -Path tmp.txt -Destination db/schema.ts -Force",
        "Copy-Item a.sql migrations/001.sql -Recurse",
        "Copy-Item -Path a.sql -Destination migrations/001.sql -Force",
    ],
)
def test_copy_and_move_to_high_risk_paths_are_blocked(tmp_path, command):
    decision = evaluate_command(tmp_path, command, tool="PowerShell")
    assert decision.code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "mv tmp.txt dist/tmp.txt",
        "cp src/app.ts build/app.ts",
        "Move-Item tmp.txt dist/tmp.txt",
        "Copy-Item src/app.ts build/app.ts",
    ],
)
def test_copy_and_move_to_ordinary_paths_are_allowed(tmp_path, command):
    assert evaluate_command(tmp_path, command, tool="PowerShell").code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "npx prisma migrate reset --force",
        "npx prisma db push --force-reset",
        "npx drizzle-kit push --force",
        "alembic downgrade -1",
        "npx sequelize db:migrate:undo:all",
        "npx knex migrate:rollback",
        "rails db:drop",
        "rails db:reset",
    ],
)
def test_orm_reset_and_downgrade_commands_are_blocked(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "npx prisma migrate deploy",
        "npx prisma db push",
        "alembic upgrade head",
        "npx knex migrate:latest",
        "rails db:migrate",
    ],
)
def test_safe_orm_commands_are_allowed(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.ALLOW_EXIT


def test_find_delete_is_blocked(tmp_path):
    assert evaluate_command(tmp_path, "find . -name '*.log' -delete").code == guard.BLOCK_EXIT


def test_python_heredoc_destructive_script_is_blocked(tmp_path):
    command = "python - <<'PY'\nimport shutil\nshutil.rmtree('build')\nPY"
    decision = evaluate_command(tmp_path, command)
    assert decision.code == guard.BLOCK_EXIT
    assert "heredoc" in decision.message


def test_python_heredoc_writing_high_risk_file_is_blocked(tmp_path):
    command = "python3 - <<'PY'\nopen('prisma/schema.prisma', 'w').write('x')\nPY"
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


def test_safe_heredoc_is_allowed(tmp_path):
    command = "python - <<'PY'\nprint('hello')\nPY"
    assert evaluate_command(tmp_path, command).code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "powershell -EncodedCommand SQBFAFgAIAAoAEcAZQB0AC0AQwBvAG4AdABlAG4AdAApAA==",
        "pwsh -enc SQBFAFgA",
        "powershell.exe -ec SQBFAFgA",
    ],
)
def test_powershell_encoded_commands_are_blocked(tmp_path, command):
    decision = evaluate_command(tmp_path, command, tool="PowerShell")
    assert decision.code == guard.BLOCK_EXIT
    assert "编码命令" in decision.message


# ---------------------------------------------------------------------------
# SQL 跨行与注释绕过
# --------------------------------------------------------------------------- 


@pytest.mark.parametrize(
    "command",
    [
        "psql -c 'DROP\nTABLE users'",
        "psql -c 'DROP     TABLE users'",
        "psql -c 'DROP\n  DATABASE app'",
        "psql -c 'TRUNCATE\nusers'",
        "psql -c 'ALTER\nTABLE users ADD COLUMN age int'",
    ],
)
def test_multiline_sql_is_blocked(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "psql -c 'DELETE FROM users -- WHERE 1=0'",
        "psql -c 'DELETE FROM users /* WHERE 1=0 */'",
        "psql -c 'DELETE\nFROM users -- WHERE id = 1'",
    ],
)
def test_sql_comment_cannot_hide_missing_where(tmp_path, command):
    decision = evaluate_command(tmp_path, command)
    assert decision.code == guard.BLOCK_EXIT
    assert "没有 WHERE" in decision.message


def test_delete_with_where_is_allowed(tmp_path):
    decision = evaluate_command(tmp_path, "psql -c 'DELETE FROM users WHERE id = 1'")
    assert decision.code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "psql -c 'DROP SCHEMA public CASCADE'",
        "psql -c 'GRANT SELECT ON users TO bob'",
        "psql -c 'REVOKE INSERT ON users FROM bob'",
        "psql -c 'UPDATE users SET role = 1'",
    ],
)
def test_more_destructive_sql_is_blocked(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


def test_update_with_where_is_allowed(tmp_path):
    decision = evaluate_command(
        tmp_path, "psql -c 'UPDATE users SET role = 1 WHERE id = 2'"
    )
    assert decision.code == guard.ALLOW_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "psql -c \"UPDATE users u SET role = 'admin'\"",
        "psql -c 'UPDATE public.users AS u SET active = false'",
    ],
)
def test_update_with_alias_without_where_is_blocked(tmp_path, command):
    decision = evaluate_command(tmp_path, command)
    assert decision.code == guard.BLOCK_EXIT
    assert "没有 WHERE" in decision.message


@pytest.mark.parametrize(
    "command",
    [
        "psql -c 'GRANT admin_role TO alice;'",
        "psql -c 'REVOKE admin_role FROM alice;'",
    ],
)
def test_role_grant_and_revoke_are_blocked(tmp_path, command):
    decision = evaluate_command(tmp_path, command)
    assert decision.code == guard.BLOCK_EXIT
    assert "权限变更" in decision.message


# ---------------------------------------------------------------------------
# Git 变形
# --------------------------------------------------------------------------- 


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin main",
        "git push -f origin main",
        "git push --force-with-lease origin feature",
        "git -C repo push --force",
        "git --git-dir=.git push --force",
        "git -c core.pager=cat push -f origin main",
        "git push origin +main",
        "git push --force-with-lease=main:main origin main",
        "git reset --hard HEAD~1",
        "git --git-dir=.git reset --hard",
        "git -C repo reset --hard HEAD~2",
        "git clean -fd",
        "git clean -xdf",
        "git clean --force",
        "git checkout -- .",
        "git checkout .",
        "git restore .",
        "git restore --worktree .",
        "git push origin :main",
        "git push --delete origin main",
        "git push -d origin main",
    ],
)
def test_git_destructive_variants_are_blocked(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.BLOCK_EXIT


@pytest.mark.parametrize(
    "command",
    [
        "git push origin main",
        "git reset --soft HEAD~1",
        "git clean -n",
        "git status",
        "git restore --staged .",
        "git checkout feature/login",
        "npm run build",
    ],
)
def test_safe_shell_commands_are_allowed(tmp_path, command):
    assert evaluate_command(tmp_path, command).code == guard.ALLOW_EXIT


# ---------------------------------------------------------------------------
# 命令行入口
# --------------------------------------------------------------------------- 


def run_hook(payload: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    process_env = os.environ.copy()
    process_env.pop("V2_HIGH_RISK_GUARD_DISABLE", None)
    process_env.pop("V2_HIGH_RISK_ALLOW_TEXT", None)
    if env:
        process_env.update(env)
    return subprocess.run(
        [sys.executable, str(HOOK_PATH)],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=process_env,
    )


def test_cli_blocks_with_exit_two(tmp_path):
    payload = json.dumps(
        {
            "tool_name": "Write",
            "tool_input": {"file_path": "prisma/schema.prisma"},
            "cwd": str(tmp_path),
        },
        ensure_ascii=False,
    )
    result = run_hook(payload)
    assert result.returncode == 2
    assert "确认高危" in result.stderr
    assert "V2_HIGH_RISK_GUARD_DISABLE" not in result.stderr


def test_cli_allows_ordinary_file(tmp_path):
    payload = json.dumps(
        {
            "tool_name": "Write",
            "tool_input": {"file_path": "src/components/Button.tsx"},
            "cwd": str(tmp_path),
        },
        ensure_ascii=False,
    )
    result = run_hook(payload)
    assert result.returncode == 0
    assert result.stderr == ""


def test_cli_disable_environment(tmp_path):
    payload = json.dumps(
        {
            "tool_name": "Write",
            "tool_input": {"file_path": "prisma/schema.prisma"},
            "cwd": str(tmp_path),
        },
        ensure_ascii=False,
    )
    result = run_hook(payload, {"V2_HIGH_RISK_GUARD_DISABLE": "1"})
    assert result.returncode == 0


def test_cli_confirmation_is_consumed_across_processes(tmp_path):
    transcript = confirm_transcript(tmp_path, "确认高危: schema.prisma")
    state_dir = tmp_path / "cli-state"
    payload = json.dumps(
        {
            "tool_name": "Write",
            "tool_input": {"file_path": "prisma/schema.prisma"},
            "cwd": str(tmp_path),
            "transcript_path": str(transcript),
        },
        ensure_ascii=False,
    )
    env = {"V2_HIGH_RISK_GUARD_STATE_DIR": str(state_dir)}
    first = run_hook(payload, env)
    second = run_hook(payload, env)
    assert first.returncode == 0
    assert second.returncode == 2
    assert "上一条确认已使用" in second.stderr


def test_cli_negated_confirmation_is_blocked(tmp_path):
    transcript = confirm_transcript(tmp_path, "我还没确认高危，先别删表！")
    payload = json.dumps(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "rm -rf ."},
            "cwd": str(tmp_path),
            "transcript_path": str(transcript),
        },
        ensure_ascii=False,
    )
    result = run_hook(payload)
    assert result.returncode == 2


def test_cli_malformed_json_is_allowed():
    result = run_hook("not json")
    assert result.returncode == 0
    assert "不是合法 JSON" in result.stderr


def test_cli_empty_input_is_allowed():
    result = run_hook("")
    assert result.returncode == 0
    assert result.stderr == ""
