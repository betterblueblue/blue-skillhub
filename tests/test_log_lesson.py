"""log_lesson.py 的单元测试。

所有用例都写到 tmp_path 里，不会碰用户真实的 ~/.blue-skillhub/ 目录。
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


SCRIPTS_DIR = (
    Path(__file__).resolve().parents[1] / "skills" / "evolve-skills" / "scripts"
)
SCRIPT_PATH = SCRIPTS_DIR / "log_lesson.py"
TZ = timezone(timedelta(hours=8))
FIXED_TIME = datetime(2026, 12, 11, 9, 30, 0, tzinfo=TZ)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "log_lesson",
        SCRIPT_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


lesson_log = load_module()


@pytest.fixture(autouse=True)
def isolate_env(monkeypatch):
    """让测试不读开发机上的环境变量。"""

    monkeypatch.delenv(lesson_log.ENV_INBOX, raising=False)


def run_cli(capsys, *args):
    """在进程内调用命令行入口，返回退出码和输出。"""

    code = lesson_log.main([str(arg) for arg in args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def add_args(
    *,
    path: Path | None = None,
    skill: str = "verify-adversarial",
    mistake: str = "漏掉空值检查",
    correction: str = "补充空值测试",
    tier: str = "skill",
    project: str | None = None,
    evidence: str | None = None,
    no_dedup: bool = False,
) -> list[str]:
    """拼出 add 子命令的参数。"""

    args: list[str] = []
    if path is not None:
        args.extend(["--file", str(path)])
    args.extend(
        [
            "add",
            "--skill",
            skill,
            "--mistake",
            mistake,
            "--correction",
            correction,
            "--tier",
            tier,
        ]
    )
    if project is not None:
        args.extend(["--project", project])
    if evidence is not None:
        args.extend(["--evidence", evidence])
    if no_dedup:
        args.append("--no-dedup")
    return args


def base_add_args(path: Path) -> list[str]:
    """拼出一组合法的 add 参数，方便在末尾追加覆盖项。"""

    return [
        "--file",
        str(path),
        "add",
        "--skill",
        "verify-adversarial",
        "--mistake",
        "示例错误",
        "--correction",
        "示例纠正",
        "--tier",
        "skill",
    ]


def make_record(number: int, **overrides) -> dict:
    """造一条用于筛选和统计的错题记录。"""

    record = {
        "id": f"L-20261211-{number:02d}",
        "created_at": "2026-12-11T09:00:00+08:00",
        "updated_at": "2026-12-11T09:00:00+08:00",
        "skill": "verify-adversarial",
        "mistake": f"示例错误 {number}",
        "correction": f"示例纠正 {number}",
        "tier": "skill",
        "project": "",
        "evidence": "",
        "count": 1,
        "status": "open",
        "resolution": "",
    }
    record.update(overrides)
    return record


def write_records(path: Path, records: list[dict]) -> None:
    """直接把记录写成 JSONL 文件。"""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )


def read_records(path: Path) -> list[dict]:
    """读出账本里的全部 JSON 记录。"""

    records: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


def test_add_creates_parent_directory_and_record(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "home" / ".blue-skillhub" / "evolution-inbox.jsonl"
    assert not ledger.parent.exists()

    code, out, err = run_cli(
        capsys,
        *add_args(
            path=ledger,
            skill="high-risk-guard.py",
            mistake="没有拦住危险命令",
            correction="补充高风险命令检查",
            tier="script",
            project="demo",
            evidence="FIX-01",
        ),
    )

    assert code == 0, err
    assert err == ""
    assert "已记录错题 L-20261211-01" in out
    assert ledger.is_file()

    records = read_records(ledger)
    assert len(records) == 1
    record = records[0]
    assert record["id"] == "L-20261211-01"
    assert record["created_at"] == "2026-12-11T09:30:00+08:00"
    assert record["updated_at"] == "2026-12-11T09:30:00+08:00"
    assert record["skill"] == "high-risk-guard.py"
    assert record["mistake"] == "没有拦住危险命令"
    assert record["correction"] == "补充高风险命令检查"
    assert record["tier"] == "script"
    assert record["project"] == "demo"
    assert record["evidence"] == "FIX-01"
    assert record["count"] == 1
    assert record["status"] == "open"
    assert record["resolution"] == ""

    # 写入完成后不应该留下临时文件。
    assert not list(tmp_path.rglob("*.tmp"))


def test_same_day_ids_increase(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "inbox.jsonl"

    code, _, _ = run_cli(
        capsys, *add_args(path=ledger, mistake="第一条错误")
    )
    assert code == 0
    code, _, _ = run_cli(
        capsys, *add_args(path=ledger, mistake="第二条错误")
    )
    assert code == 0

    records = read_records(ledger)
    assert [record["id"] for record in records] == [
        "L-20261211-01",
        "L-20261211-02",
    ]


def test_next_id_continues_after_existing_number(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "inbox.jsonl"
    write_records(ledger, [make_record(7)])

    code, out, _ = run_cli(
        capsys, *add_args(path=ledger, mistake="新的错误")
    )

    assert code == 0
    assert "L-20261211-08" in out
    assert read_records(ledger)[-1]["id"] == "L-20261211-08"


def test_duplicate_open_lesson_is_merged(tmp_path, capsys, monkeypatch):
    clock = {"now": FIXED_TIME}
    monkeypatch.setattr(lesson_log, "now_local", lambda: clock["now"])
    ledger = tmp_path / "inbox.jsonl"

    code, _, _ = run_cli(
        capsys,
        *add_args(
            path=ledger,
            mistake="漏掉   边界\t条件",
            correction="先补空值测试",
            evidence="FIX-01",
        ),
    )
    assert code == 0

    clock["now"] = FIXED_TIME + timedelta(hours=2)
    code, out, err = run_cli(
        capsys,
        *add_args(
            path=ledger,
            mistake="  漏掉 边界 条件  ",
            correction="先补空值和极值测试",
            evidence="FIX-02",
        ),
    )

    assert code == 0, err
    assert "已合并到已有错题 L-20261211-01（累计出现 2 次）" in out

    records = read_records(ledger)
    assert len(records) == 1
    record = records[0]
    assert record["count"] == 2
    assert record["correction"] == "先补空值和极值测试"
    assert record["evidence"] == "FIX-02"
    assert record["created_at"] == "2026-12-11T09:30:00+08:00"
    assert record["updated_at"] == "2026-12-11T11:30:00+08:00"

    # 再合并一次，累计次数继续增加，旧证据不会被空值覆盖。
    code, out, _ = run_cli(
        capsys, *add_args(path=ledger, mistake="漏掉 边界 条件")
    )
    assert code == 0
    assert "累计出现 3 次" in out
    record = read_records(ledger)[0]
    assert record["count"] == 3
    assert record["evidence"] == "FIX-02"


def test_dedup_only_considers_open_records(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "inbox.jsonl"
    write_records(ledger, [make_record(1, status="applied")])

    code, out, _ = run_cli(
        capsys, *add_args(path=ledger, mistake="示例错误 1")
    )

    assert code == 0
    assert "已记录错题" in out
    records = read_records(ledger)
    assert len(records) == 2
    assert records[1]["id"] == "L-20261211-02"
    assert records[1]["count"] == 1


def test_no_dedup_creates_another_record(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "inbox.jsonl"

    code, _, _ = run_cli(capsys, *add_args(path=ledger))
    assert code == 0
    code, out, _ = run_cli(capsys, *add_args(path=ledger, no_dedup=True))
    assert code == 0
    assert "已合并" not in out

    records = read_records(ledger)
    assert len(records) == 2
    assert [record["id"] for record in records] == [
        "L-20261211-01",
        "L-20261211-02",
    ]
    assert [record["count"] for record in records] == [1, 1]


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        (["--skill", "   "], "不能为空"),
        (["--mistake", ""], "不能为空"),
        (["--correction", " \t\n "], "不能为空"),
        (["--mistake", "错" * 301], "最多 300 个字符"),
        (["--correction", "改" * 301], "最多 300 个字符"),
        (["--project", "项" * 81], "最多 80 个字符"),
        (["--evidence", "证" * 161], "最多 160 个字符"),
    ],
)
def test_add_rejects_empty_or_overlong_fields(
    tmp_path, capsys, extra, expected
):
    ledger = tmp_path / "inbox.jsonl"

    code, out, err = run_cli(capsys, *base_add_args(ledger), *extra)

    assert code == 1
    assert expected in err
    assert out == ""
    assert not ledger.exists()


def test_add_missing_required_fields_uses_chinese_error(tmp_path, capsys):
    ledger = tmp_path / "inbox.jsonl"

    with pytest.raises(SystemExit) as excinfo:
        lesson_log.main(["--file", str(ledger), "add", "--skill", "x"])

    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "缺少必填参数" in err
    assert "--mistake" in err
    assert "参数错误" in err
    assert not ledger.exists()


def test_invalid_tier_uses_chinese_error(tmp_path, capsys):
    ledger = tmp_path / "inbox.jsonl"

    with pytest.raises(SystemExit) as excinfo:
        lesson_log.main(
            [
                "--file",
                str(ledger),
                "add",
                "--skill",
                "x",
                "--mistake",
                "y",
                "--correction",
                "z",
                "--tier",
                "team",
            ]
        )

    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "不可用" in err
    assert "可选值" in err


def test_list_filters_status_tier_and_json(tmp_path, capsys):
    ledger = tmp_path / "inbox.jsonl"
    write_records(
        ledger,
        [
            make_record(1),
            make_record(2, tier="script", skill="high-risk-guard.py"),
            make_record(3, status="applied"),
            make_record(4, status="rejected", tier="shared"),
            make_record(5, status="project_only", tier="project"),
        ],
    )

    code, out, err = run_cli(capsys, "--file", str(ledger), "list")
    assert code == 0
    assert err == ""
    assert "L-20261211-01" in out
    assert "L-20261211-02" in out
    assert "L-20261211-03" not in out
    assert "L-20261211-04" not in out
    assert "L-20261211-05" not in out

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "list", "--status", "all"
    )
    assert code == 0
    for number in range(1, 6):
        assert f"L-20261211-{number:02d}" in out

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "list", "--status", "applied"
    )
    assert code == 0
    assert "L-20261211-03" in out
    assert "L-20261211-01" not in out

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "list", "--tier", "script"
    )
    assert code == 0
    assert "L-20261211-02" in out
    assert "L-20261211-01" not in out

    code, out, err = run_cli(
        capsys,
        "--file",
        str(ledger),
        "list",
        "--status",
        "all",
        "--tier",
        "project",
    )
    assert code == 0
    assert "L-20261211-05" in out
    assert "L-20261211-01" not in out

    # --file 放在子命令后面也生效。
    code, out, err = run_cli(
        capsys,
        "list",
        "--file",
        str(ledger),
        "--status",
        "all",
        "--json",
    )
    assert code == 0
    payload = json.loads(out)
    assert [record["id"] for record in payload] == [
        f"L-20261211-{number:02d}" for number in range(1, 6)
    ]

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "list", "--tier", "project"
    )
    assert code == 0
    assert "没有符合条件的错题记录" in out


def test_list_missing_and_empty_ledger(tmp_path, capsys):
    missing = tmp_path / "missing.jsonl"

    code, out, err = run_cli(capsys, "--file", str(missing), "list")
    assert code == 0
    assert "暂无错题记录" in out
    assert err == ""
    assert not missing.exists()

    code, out, err = run_cli(
        capsys, "--file", str(missing), "list", "--json"
    )
    assert code == 0
    assert json.loads(out) == []
    assert not missing.exists()

    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    code, out, err = run_cli(capsys, "--file", str(empty), "list")
    assert code == 0
    assert "暂无错题记录" in out


def test_list_skips_corrupt_lines(tmp_path, capsys):
    ledger = tmp_path / "inbox.jsonl"
    good_one = make_record(1)
    good_two = make_record(2, status="applied")
    ledger.write_text(
        "\n".join(
            [
                json.dumps(good_one, ensure_ascii=False),
                "{这不是 JSON",
                "",
                "[1, 2, 3]",
                json.dumps(good_two, ensure_ascii=False),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "list", "--status", "all"
    )
    assert code == 0
    assert "L-20261211-01" in out
    assert "L-20261211-02" in out
    assert "警告" in err
    assert "第 2 行" in err
    assert "第 4 行" in err
    assert "已跳过" in err

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "list", "--json"
    )
    assert code == 0
    payload = json.loads(out)
    assert [record["id"] for record in payload] == ["L-20261211-01"]


def test_add_keeps_corrupt_lines(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "inbox.jsonl"
    ledger.write_text(
        json.dumps(make_record(1), ensure_ascii=False)
        + "\n"
        + "这一行不是 JSON\n",
        encoding="utf-8",
    )

    code, out, err = run_cli(
        capsys,
        *add_args(path=ledger, mistake="新的错误", no_dedup=True),
    )

    assert code == 0, err
    assert "第 2 行" in err
    text = ledger.read_text(encoding="utf-8")
    assert "这一行不是 JSON" in text
    records = [
        json.loads(line)
        for line in text.splitlines()
        if line.startswith("{")
    ]
    assert len(records) == 2
    assert records[0]["id"] == "L-20261211-01"
    assert records[1]["id"] == "L-20261211-02"


def test_mark_updates_status_and_note(tmp_path, capsys, monkeypatch):
    clock = {"now": FIXED_TIME}
    monkeypatch.setattr(lesson_log, "now_local", lambda: clock["now"])
    ledger = tmp_path / "inbox.jsonl"
    code, _, _ = run_cli(capsys, *add_args(path=ledger))
    assert code == 0

    clock["now"] = FIXED_TIME + timedelta(hours=2)
    code, out, err = run_cli(
        capsys,
        "--file",
        str(ledger),
        "mark",
        "L-20261211-01",
        "--status",
        "applied",
        "--note",
        "已补充检查规则",
    )

    assert code == 0, err
    assert "applied" in out
    assert "已补充检查规则" in out

    record = read_records(ledger)[0]
    assert record["status"] == "applied"
    assert record["resolution"] == "已补充检查规则"
    assert record["created_at"] == "2026-12-11T09:30:00+08:00"
    assert record["updated_at"] == "2026-12-11T11:30:00+08:00"

    # 不带 --note 时保留原来的处理说明。
    code, out, err = run_cli(
        capsys,
        "--file",
        str(ledger),
        "mark",
        "L-20261211-01",
        "--status",
        "rejected",
    )
    assert code == 0, err
    record = read_records(ledger)[0]
    assert record["status"] == "rejected"
    assert record["resolution"] == "已补充检查规则"


def test_mark_missing_id_returns_error(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "inbox.jsonl"
    code, _, _ = run_cli(capsys, *add_args(path=ledger))
    assert code == 0

    code, out, err = run_cli(
        capsys,
        "--file",
        str(ledger),
        "mark",
        "L-20990101-01",
        "--status",
        "applied",
    )

    assert code == 1
    assert "没有找到" in err
    assert read_records(ledger)[0]["status"] == "open"

    missing = tmp_path / "missing.jsonl"
    code, out, err = run_cli(
        capsys,
        "--file",
        str(missing),
        "mark",
        "L-20261211-01",
        "--status",
        "applied",
    )
    assert code == 1
    assert "没有找到" in err
    assert not missing.exists()


def test_mark_rejects_overlong_note(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lesson_log, "now_local", lambda: FIXED_TIME)
    ledger = tmp_path / "inbox.jsonl"
    code, _, _ = run_cli(capsys, *add_args(path=ledger))
    assert code == 0

    code, out, err = run_cli(
        capsys,
        "--file",
        str(ledger),
        "mark",
        "L-20261211-01",
        "--status",
        "applied",
        "--note",
        "说" * 301,
    )

    assert code == 1
    assert "最多 300 个字符" in err
    assert read_records(ledger)[0]["status"] == "open"


def test_summary_counts_statuses_and_groups(tmp_path, capsys):
    ledger = tmp_path / "inbox.jsonl"
    write_records(
        ledger,
        [
            make_record(1, count=3),
            make_record(2, count=1),
            make_record(
                3,
                skill="high-risk-guard.py",
                tier="script",
                mistake="未检查高风险命令",
                count=2,
            ),
            make_record(
                4,
                skill="check-terms",
                tier="shared",
                mistake="漏查违禁词",
            ),
            make_record(5, status="applied"),
            make_record(
                6,
                status="rejected",
                skill="high-risk-guard.py",
                tier="script",
            ),
            make_record(
                7,
                status="project_only",
                skill="demo",
                tier="project",
            ),
        ],
    )

    code, out, err = run_cli(capsys, "--file", str(ledger), "summary")
    assert code == 0
    assert err == ""
    assert "总记录：7 条" in out
    assert "open：4 条" in out
    assert "applied：1 条" in out
    assert "rejected：1 条" in out
    assert "project_only：1 条" in out
    assert "[skill] verify-adversarial：2 条，累计出现 4 次" in out
    assert "[script] high-risk-guard.py：1 条，累计出现 2 次" in out
    assert "[shared] check-terms：1 条，累计出现 1 次" in out

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "summary", "--json"
    )
    assert code == 0
    payload = json.loads(out)
    assert payload["total"] == 7
    assert payload["statuses"] == {
        "open": 4,
        "applied": 1,
        "rejected": 1,
        "project_only": 1,
    }
    groups = {
        (group["tier"], group["skill"]): group
        for group in payload["open_groups"]
    }
    assert len(groups) == 3
    assert groups[("skill", "verify-adversarial")]["records"] == 2
    assert groups[("skill", "verify-adversarial")]["occurrences"] == 4
    assert groups[("script", "high-risk-guard.py")]["records"] == 1
    assert groups[("script", "high-risk-guard.py")]["occurrences"] == 2
    assert groups[("shared", "check-terms")]["occurrences"] == 1


def test_summary_on_missing_ledger(tmp_path, capsys):
    ledger = tmp_path / "missing.jsonl"

    code, out, err = run_cli(capsys, "--file", str(ledger), "summary")
    assert code == 0
    assert "总记录：0 条" in out
    assert "账本里还没有错题记录" in out
    assert not ledger.exists()

    code, out, err = run_cli(
        capsys, "--file", str(ledger), "summary", "--json"
    )
    assert code == 0
    assert json.loads(out) == {
        "total": 0,
        "statuses": {
            "open": 0,
            "applied": 0,
            "rejected": 0,
            "project_only": 0,
        },
        "open_groups": [],
    }
    assert not ledger.exists()


def test_env_variable_and_explicit_file_priority(
    tmp_path, capsys, monkeypatch
):
    env_ledger = tmp_path / "env" / "inbox.jsonl"
    explicit_ledger = tmp_path / "explicit" / "inbox.jsonl"
    monkeypatch.setenv(lesson_log.ENV_INBOX, str(env_ledger))

    code, out, err = run_cli(
        capsys, *add_args(mistake="环境变量路径里的错题")
    )
    assert code == 0, err
    assert env_ledger.is_file()
    assert [record["mistake"] for record in read_records(env_ledger)] == [
        "环境变量路径里的错题"
    ]

    code, out, err = run_cli(
        capsys,
        *add_args(path=explicit_ledger, mistake="显式路径里的错题"),
    )
    assert code == 0, err
    assert explicit_ledger.is_file()
    assert len(read_records(env_ledger)) == 1
    assert [
        record["mistake"] for record in read_records(explicit_ledger)
    ] == ["显式路径里的错题"]

    assert lesson_log.resolve_inbox_path(None) == env_ledger
    assert (
        lesson_log.resolve_inbox_path(str(explicit_ledger))
        == explicit_ledger
    )

    monkeypatch.delenv(lesson_log.ENV_INBOX)
    assert lesson_log.resolve_inbox_path(None) == (
        Path.home() / ".blue-skillhub" / "evolution-inbox.jsonl"
    )


def subprocess_env(**updates: str) -> dict[str, str]:
    """给子进程准备干净的环境变量。"""

    env = os.environ.copy()
    env.pop(lesson_log.ENV_INBOX, None)
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(updates)
    return env


def run_script(*args: str, env=None):
    """真实启动一次命令行脚本。"""

    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env if env is not None else subprocess_env(),
    )


def test_cli_through_subprocess(tmp_path):
    ledger = tmp_path / "sub" / "inbox.jsonl"

    result = run_script(
        "--file",
        str(ledger),
        "add",
        "--skill",
        "high-risk-guard.py",
        "--mistake",
        "没有拦住危险命令",
        "--correction",
        "补充高风险命令检查",
        "--tier",
        "script",
        "--project",
        "demo",
        "--evidence",
        "FIX-01",
    )
    assert result.returncode == 0, result.stderr
    assert "已记录错题" in result.stdout

    result = run_script("list", "--file", str(ledger), "--json")
    assert result.returncode == 0, result.stderr
    records = json.loads(result.stdout)
    assert len(records) == 1
    assert records[0]["skill"] == "high-risk-guard.py"
    assert records[0]["status"] == "open"
    assert records[0]["id"].startswith("L-")

    result = run_script(
        "--file",
        str(ledger),
        "add",
        "--skill",
        "high-risk-guard.py",
        "--mistake",
        "",
        "--correction",
        "改法",
        "--tier",
        "script",
    )
    assert result.returncode == 1
    assert "不能为空" in result.stderr

    result = run_script(
        "--file",
        str(ledger),
        "mark",
        "L-20990101-01",
        "--status",
        "applied",
    )
    assert result.returncode == 1
    assert "没有找到" in result.stderr

    env_ledger = tmp_path / "env" / "inbox.jsonl"
    result = run_script(
        "add",
        "--skill",
        "verify-adversarial",
        "--mistake",
        "环境变量记录的错题",
        "--correction",
        "改用环境变量路径",
        "--tier",
        "skill",
        env=subprocess_env(**{lesson_log.ENV_INBOX: str(env_ledger)}),
    )
    assert result.returncode == 0, result.stderr
    assert env_ledger.is_file()
    assert len(read_records(env_ledger)) == 1
