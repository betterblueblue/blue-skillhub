"""check_wave_isolation.py 的单元测试。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "wave-dispatch" / "scripts"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "check_wave_isolation",
        SCRIPTS_DIR / "check_wave_isolation.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


wave_isolation = load_module()


def write_waves(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "WAVES.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_normalize_path_resolves_dot_segments(tmp_path):
    assert wave_isolation.normalize_path("src/pages/../api/user.ts") == "src/api/user.ts"
    assert wave_isolation.normalize_path("src/api/./user.ts") == "src/api/user.ts"
    assert wave_isolation.normalize_path("src\\api\\") == "src/api"
    assert wave_isolation.normalize_path("../outside") == "../outside"


def test_same_wave_with_different_paths_passes(tmp_path):
    path = write_waves(
        tmp_path,
        """# 波次

## Wave 1

### T1: 后端接口

- 独占写入：`src/api/`

### T2: 前端页面

- 独占写入：`src/pages/`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed
    assert report.conflicts == []


def test_same_file_in_different_waves_is_allowed(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 第一波改配置

- 独占写入：`src/shared/config.ts`

## Wave 2

### T1: 第二波继续改

- 独占写入：`src/shared/config.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed


def test_identical_paths_in_same_wave_fail(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 接口

- 独占写入：`src/api/user.ts`

### T2: 页面

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    combined = "\n".join(report.conflicts)
    assert "路径完全相同" in combined
    assert "T1: 接口" in combined
    assert "T2: 页面" in combined


def test_dot_segment_path_conflicts_after_normalization(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 绕路写法

- 独占写入：`src/pages/../api/user.ts`

### T2: 直达写法

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "路径完全相同" in "\n".join(report.conflicts)


def test_hidden_paths_conflict_with_dot_prefix(tmp_path):
    for name in (".env", ".github/workflows/ci.yml"):
        for prefix in ("./", "././"):
            path = write_waves(tmp_path, f"""## Wave 1
### T1: 原路径
- 独占写入：`{name}`
### T2: 相对路径
- 独占写入：`{prefix}{name}`
""")
            report = wave_isolation.analyze_file(path)
            assert f"`{name}` 与 `{name}`" in "\n".join(report.conflicts)
            assert wave_isolation.clean_path_item(name) != name[1:]


def test_case_insensitive_paths_conflict(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 大写目录

- 独占写入：`src/Api/User.ts`

### T2: 小写目录

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "路径完全相同" in "\n".join(report.conflicts)


def test_parent_child_overlap_fails(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 整个源码目录

- 独占写入：`src/`

### T2: 单个文件

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "父子目录或文件包含关系" in "\n".join(report.conflicts)


def test_wildcard_overlap_fails(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 接口目录

- 独占写入：`src/api/*`

### T2: 具体文件

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "通配符" in "\n".join(report.conflicts)


def test_wave_zero_shared_schema_requires_serial_integration(tmp_path):
    path = write_waves(tmp_path, """## 共享文件清单
- `db/schema.sql`

## Wave 0
### T1: 建表
- 独占写入：`db/schema.sql`
### T2: 基础骨架
- 独占写入：`src/base/`
""")
    report = wave_isolation.analyze_file(path)
    assert len(report.conflicts) == 1
    assert "db/schema.sql" in report.conflicts[0]
    assert "第 0 波结束后的串行集成任务" in report.conflicts[0]


def test_shared_file_list_is_enforced(tmp_path):
    path = write_waves(
        tmp_path,
        """## 共享文件清单

- `src/app/main.ts`
- `src/config/`

## Wave 1

### T1: 改配置

- 独占写入：`src/config/app.json`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    combined = "\n".join(report.conflicts)
    assert "共享文件清单" in combined
    assert "src/config/" in combined


def test_shared_file_wildcard_is_enforced(tmp_path):
    path = write_waves(
        tmp_path,
        """## 共享文件

- `src/*.config.ts`

## Wave 1

### T1: 改配置

- 独占写入：`src/app.config.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "共享文件清单" in "\n".join(report.conflicts)


def test_shared_file_none_marker_is_ignored(tmp_path):
    path = write_waves(
        tmp_path,
        """## 共享文件清单

- 无

## Wave 1

### T1: 单任务

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed


def test_bold_write_line_is_parsed(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 加粗写法

- **独占写入**：`src/api/`

### T2: 普通写法

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "父子目录或文件包含关系" in "\n".join(report.conflicts)


def test_underscore_bold_write_line_is_parsed(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 下划线写法

- __独占写入__：`src/api/`

### T2: 普通写法

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed


def test_mixed_backtick_and_plain_paths_are_all_parsed(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 混写路径

- 独占写入：`src/api/user.ts`, src/api/order.ts

### T2: 只写裸路径

- 独占写入：src/api/order.ts
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "src/api/order.ts" in "\n".join(report.conflicts)


def test_windows_backslashes_are_normalized(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: Windows 路径

- 独占写入：`src\\api\\`

### T2: 正斜杠路径

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed


def test_missing_write_scope_line_fails(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 没有写范围

这里只写了任务说明。
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "缺少「- 独占写入：」行" in "\n".join(report.errors)


def test_none_and_readonly_scopes_are_empty(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 只读任务

- 独占写入：只读

### T2: 无写入任务

- 独占写入：无
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed


def test_empty_write_scope_fails_instead_of_silently_passing(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 空范围

- 独占写入：

### T2: 正常任务

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "没有解析出任何路径" in "\n".join(report.errors)


def test_one_space_indented_sublist_is_parsed(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 子列表写法

- 独占写入：
 - `src/api/`
 - `src/models/user.ts`

### T2: 冲突任务

- 独占写入：`src/api/user.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "src/api" in "\n".join(report.conflicts)


def test_orphan_task_is_reported(tmp_path):
    path = write_waves(
        tmp_path,
        """### T1: 没有波次

- 独占写入：`src/a.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "出现在任何波次之外" in "\n".join(report.errors)


def test_cli_exit_codes(tmp_path):
    good = write_waves(
        tmp_path,
        """## Wave 1

### T1: 接口

- 独占写入：`src/api/`
""",
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "check_wave_isolation.py"), str(good)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0
    assert "检查通过" in result.stdout

    conflict_dir = tmp_path / "conflict"
    conflict_dir.mkdir()
    conflict = write_waves(
        conflict_dir,
        """## Wave 1

### T1: 接口

- 独占写入：`src/api/`

### T2: 页面

- 独占写入：`src/api/user.ts`
""",
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "check_wave_isolation.py"), str(conflict)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 1
    assert "冲突" in result.stdout


def test_single_level_wildcard_does_not_match_deeper_file(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 配置文件

- 独占写入：`src/*.config.ts`

### T2: 深层页面

- 独占写入：`src/pages/home.tsx`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed, report.conflicts


def test_root_wildcard_does_not_match_nested_file(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 环境文件

- 独占写入：`*.env`

### T2: 页面

- 独占写入：`src/pages/home.tsx`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed, report.conflicts


def test_root_wildcard_matches_root_file(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 环境文件

- 独占写入：`*.env`

### T2: 根目录配置

- 独占写入：`config.env`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "通配符" in "\n".join(report.conflicts)


def test_single_level_wildcard_matches_direct_child_directory(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 源码一级目录

- 独占写入：`src/*`

### T2: 深层页面

- 独占写入：`src/pages/home.tsx`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "通配符" in "\n".join(report.conflicts)


def test_single_level_wildcard_conflicts_with_parent_directory(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 配置文件

- 独占写入：`src/*.config.ts`

### T2: 整个源码目录

- 独占写入：`src`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "通配符" in "\n".join(report.conflicts)


def test_recursive_wildcard_respects_extension(tmp_path):
    (tmp_path / "css").mkdir()
    (tmp_path / "ts").mkdir()
    css_report = wave_isolation.analyze_file(
        write_waves(
            tmp_path / "css",
            """## Wave 1

### T1: TypeScript 脚本

- 独占写入：`src/**/*.ts`

### T2: 样式文件

- 独占写入：`src/pages/a.css`
""",
        )
    )
    assert not css_report.failed, css_report.conflicts

    ts_report = wave_isolation.analyze_file(
        write_waves(
            tmp_path / "ts",
            """## Wave 1

### T1: TypeScript 脚本

- 独占写入：`src/**/*.ts`

### T2: 页面脚本

- 独占写入：`src/pages/a.ts`
""",
        )
    )
    assert ts_report.failed
    assert "通配符" in "\n".join(ts_report.conflicts)


def test_recursive_wildcard_without_extension_covers_everything(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 整个源码目录树

- 独占写入：`src/**`

### T2: 样式文件

- 独占写入：`src/pages/a.css`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "通配符" in "\n".join(report.conflicts)


def test_same_directory_different_prefix_wildcards_do_not_conflict(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 用户接口

- 独占写入：`src/api/user*.ts`

### T2: 订单接口

- 独占写入：`src/api/order*.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed, report.conflicts


def test_shared_single_level_wildcard_does_not_conflict_with_deeper_recursive_wildcard(
    tmp_path,
):
    path = write_waves(
        tmp_path,
        """## 共享文件清单

- `src/*.config.ts`

## Wave 1

### T1: 页面脚本

- 独占写入：`src/pages/**/*.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed, report.conflicts


def test_single_level_wildcard_conflicts_with_same_directory_recursive_wildcard(
    tmp_path,
):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 配置文件

- 独占写入：`src/*.config.ts`

### T2: 全部脚本

- 独占写入：`src/**/*.ts`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert report.failed
    assert "通配符" in "\n".join(report.conflicts)


def test_wildcard_overlap_rules_are_order_independent():
    assert not wave_isolation.wildcard_patterns_overlap(
        "src/pages/**/*.ts", "src/*.config.ts"
    )
    assert not wave_isolation.wildcard_patterns_overlap(
        "src/*.config.ts", "src/pages/**/*.ts"
    )
    assert wave_isolation.wildcard_patterns_overlap(
        "src/pages/**/*.ts", "src/*"
    )


def test_bracket_remark_path_is_not_a_write_scope(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 接口

- 独占写入：`src/api/user.ts`（参考 docs/api.md 接口）

### T2: 文档

- 独占写入：`docs/api.md`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed, report.conflicts


def test_split_inline_paths_drops_bracket_remarks():
    assert wave_isolation.split_inline_paths(
        "`src/api/user.ts`（参考 docs/api.md 接口）"
    ) == ["src/api/user.ts"]
    assert wave_isolation.split_inline_paths(
        "`src/api/user.ts` (see docs/api.md for details)"
    ) == ["src/api/user.ts"]


def test_split_inline_paths_keeps_route_group_parentheses():
    assert wave_isolation.split_inline_paths(
        "`src/app/(marketing)/page.tsx`（路由分组）"
    ) == ["src/app/(marketing)/page.tsx"]


def test_fenced_code_block_is_ignored_in_waves(tmp_path):
    path = write_waves(
        tmp_path,
        """## Wave 1

### T1: 正常任务

- 独占写入：`src/api/`

```md
### T2: 讲解用的示例任务

- 独占写入：`src/api/user.ts`
```
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed, report.conflicts


def test_fenced_code_block_is_ignored_in_shared_paths(tmp_path):
    path = write_waves(
        tmp_path,
        """## 共享文件清单

```md
- `src/config/`
```

## Wave 1

### T1: 改配置

- 独占写入：`src/config/app.json`
""",
    )
    report = wave_isolation.analyze_file(path)
    assert not report.failed, report.conflicts
