#!/usr/bin/env python3
"""一键渲染 docs/assets 中的 V2 视觉素材。"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple


ASSET_DIR = Path(__file__).resolve().parent

SOURCE_FILES = {
    "guard": ASSET_DIR / "v2-guard-demo.html",
    "overview": ASSET_DIR / "v2-workflow-overview.html",
    "ui": ASSET_DIR / "v2-ui-before-after.html",
}

OUTPUT_FILES = {
    "guard": ASSET_DIR / "v2-guard-demo.gif",
    "overview": ASSET_DIR / "v2-workflow-overview.png",
    "ui": ASSET_DIR / "v2-ui-before-after.png",
}

VIEWPORTS = {
    "guard": {"width": 960, "height": 600},
    "overview": {"width": 1240, "height": 720},
    "ui": {"width": 1440, "height": 840},
}

RESIZE_FILTER = "fps=20,scale=920:-1:flags=lanczos"
PALETTE_FILTER = f"{RESIZE_FILTER},palettegen=stats_mode=diff"
PALETTE_USE_FILTER = (
    f"{RESIZE_FILTER}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=3"
)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="从 docs/assets 中的 HTML 源码渲染 V2 视觉素材。"
    )
    parser.add_argument(
        "--only",
        choices=("guard", "overview", "ui", "all"),
        default="all",
        help="只渲染指定素材，默认渲染全部。",
    )
    parser.add_argument(
        "--keep-key-frames",
        type=Path,
        metavar="DIR",
        help="把 GIF 的代表帧复制到指定目录，方便人工查看。",
    )
    return parser.parse_args(argv)


def select_targets(only: str) -> List[str]:
    if only == "all":
        return ["guard", "overview", "ui"]
    return [only]


def load_sync_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "找不到 playwright.sync_api。请先安装 Python Playwright，"
            "并执行 python -m playwright install chromium。"
        ) from exc
    return sync_playwright


def check_inputs(targets: Sequence[str]) -> None:
    missing = [
        SOURCE_FILES[target]
        for target in targets
        if not SOURCE_FILES[target].is_file()
    ]
    if missing:
        details = "\n".join(f"  - {path}" for path in missing)
        raise RuntimeError(f"找不到 HTML 源码：\n{details}")

    if "guard" in targets and shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "系统 PATH 中找不到 ffmpeg。请先安装 ffmpeg，"
            "并确认命令行可以直接运行 ffmpeg。"
        )


def launch_browser(playwright: Any) -> Any:
    try:
        return playwright.chromium.launch()
    except Exception as exc:
        raise RuntimeError(
            "启动 Chromium 失败。请确认已执行 python -m playwright install chromium。"
        ) from exc


def run_ffmpeg(command: List[str], cwd: Path) -> None:
    result = subprocess.run(
        command,
        cwd=str(cwd),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        output = (result.stderr or result.stdout or "").strip()
        tail = "\n".join(output.splitlines()[-12:])
        detail = f"\n{tail}" if tail else ""
        raise RuntimeError(f"ffmpeg 处理失败。{detail}")


def describe_output(path: Path) -> str:
    size = path.stat().st_size
    return f"{path}（{size} 字节，{size / 1024:.1f} KB）"


def choose_key_frames(total: int) -> List[Tuple[str, int]]:
    picked: List[Tuple[str, int]] = []
    for label, ratio in (("30pct", 0.30), ("65pct", 0.65), ("final", 1.0)):
        index = min(total - 1, max(0, int(total * ratio) - 1))
        if index not in [item[1] for item in picked]:
            picked.append((label, index))
    return picked


def copy_key_frames(
    frame_dir: Path, total: int, target_dir: Path
) -> List[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    copied: List[Path] = []
    for label, index in choose_key_frames(total):
        source = frame_dir / f"{index:04d}.png"
        destination = target_dir / f"key-{label}-{index:04d}.png"
        shutil.copy2(source, destination)
        copied.append(destination)
    return copied


def render_guard(
    sync_playwright: Any, keep_key_frames: Optional[Path]
) -> Tuple[Path, int, float, List[Path]]:
    source = SOURCE_FILES["guard"]
    output = OUTPUT_FILES["guard"]
    copied: List[Path] = []

    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        try:
            page = browser.new_page(
                viewport=VIEWPORTS["guard"], device_scale_factor=2
            )
            page.goto(source.as_uri())
            page.wait_for_function("() => window.FRAMES > 0")

            total = page.evaluate("() => window.FRAMES")
            holds = page.evaluate("() => window.HOLDS")
            if not isinstance(total, int) or total < 1:
                raise RuntimeError("v2-guard-demo.html 没有提供有效的 FRAMES 帧数。")
            if not isinstance(holds, (list, tuple)) or len(holds) != total:
                count = len(holds) if isinstance(holds, (list, tuple)) else "未知"
                raise RuntimeError(
                    "v2-guard-demo.html 的 HOLDS 数量与 FRAMES 不一致："
                    f"FRAMES={total}，HOLDS={count}。"
                )

            durations: List[float] = []
            for index, hold_ms in enumerate(holds):
                try:
                    durations.append(max(float(hold_ms), 40.0))
                except (TypeError, ValueError) as exc:
                    raise RuntimeError(
                        f"第 {index} 帧的 HOLDS 值无效：{hold_ms!r}。"
                    ) from exc

            window = page.locator("#win")
            with tempfile.TemporaryDirectory(prefix="v2-guard-frames-") as temp_path:
                frame_dir = Path(temp_path)

                for index in range(total):
                    page.evaluate("(n) => window.setFrame(n)", index)
                    window.screenshot(path=str(frame_dir / f"{index:04d}.png"))

                lines: List[str] = []
                for index, duration_ms in enumerate(durations):
                    lines.append(f"file '{index:04d}.png'")
                    lines.append(f"duration {duration_ms / 1000:.3f}")
                lines.append(f"file '{total - 1:04d}.png'")
                (frame_dir / "list.txt").write_text(
                    "\n".join(lines) + "\n", encoding="utf-8"
                )

                if keep_key_frames is not None:
                    copied = copy_key_frames(frame_dir, total, keep_key_frames)

                run_ffmpeg(
                    [
                        "ffmpeg",
                        "-y",
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        "list.txt",
                        "-vf",
                        PALETTE_FILTER,
                        "palette.png",
                    ],
                    cwd=frame_dir,
                )
                run_ffmpeg(
                    [
                        "ffmpeg",
                        "-y",
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        "list.txt",
                        "-i",
                        "palette.png",
                        "-lavfi",
                        PALETTE_USE_FILTER,
                        output.resolve().as_posix(),
                    ],
                    cwd=frame_dir,
                )
        finally:
            browser.close()

    return output, total, sum(durations) / 1000.0, copied


def render_static(sync_playwright: Any, target: str) -> Path:
    source = SOURCE_FILES[target]
    output = OUTPUT_FILES[target]

    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        try:
            page = browser.new_page(
                viewport=VIEWPORTS[target], device_scale_factor=2
            )
            page.goto(source.as_uri())
            page.locator("#canvas").screenshot(path=str(output))
        finally:
            browser.close()

    return output


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    targets = select_targets(args.only)
    keep_key_frames = (
        args.keep_key_frames.resolve() if args.keep_key_frames is not None else None
    )

    if keep_key_frames is not None and "guard" not in targets:
        print("提示：--keep-key-frames 只在渲染 guard 时使用，本次已忽略。")

    results: List[Tuple[Path, Optional[int], Optional[float]]] = []
    copied: List[Path] = []

    try:
        check_inputs(targets)
        sync_playwright = load_sync_playwright()

        for target in targets:
            if target == "guard":
                output, frames, duration, copied = render_guard(
                    sync_playwright, keep_key_frames
                )
                results.append((output, frames, duration))
            else:
                results.append((render_static(sync_playwright, target), None, None))
    except RuntimeError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"错误：渲染过程中出现问题：{exc}", file=sys.stderr)
        return 1

    for path in copied:
        print(f"代表帧：{path}")
    for output, frames, duration in results:
        print(f"已生成：{describe_output(output)}")
        if frames is not None and duration is not None:
            print(f"GIF 信息：{frames} 帧，总时长 {duration:.2f} 秒")

    return 0


if __name__ == "__main__":
    sys.exit(main())
