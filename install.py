#!/usr/bin/env python3
"""Install a local copy. Never fetch, overwrite, run Resolve, or modify configuration."""
import argparse
import os
import shutil
from pathlib import Path


def main():
    src = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="安装 resolve-roadtest 到本机技能目录，不覆盖已有版本")
    parser.add_argument("--codex-home", action="store_true",
                        help="使用 CODEX_HOME/skills 或 ~/.codex/skills")
    cli = parser.parse_args()
    standard = Path.home() / ".agents" / "skills"
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser() / "skills"
    name = "resolve-roadtest"
    dest = (codex if cli.codex_home else standard) / name
    for root in (standard, codex):
        prior = root / name
        if prior.exists() or prior.is_symlink():
            parser.error(f"已有同名技能，未覆盖。位置为 {prior}")
    entries = ["SKILL.md", "LICENSE", "agents/openai.yaml", "assets/subtitle-style.json",
               "references/captions.md", "references/finish.md", "references/probe.md",
               "references/resolve.md", "references/rhythm.md", "references/subtitles.md",
               "references/tools.md", "examples/route.json", "examples/dialogue.srt",
               "scripts/roadplan.py", "scripts/resolve_probe.py",
               "scripts/place_video.py", "scripts/captions.py"]
    for item in entries:
        path = src / item
        if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
            parser.error(f"请检查解压后的文件 {item}")
    if f"name: {name}\n" not in (src / "SKILL.md").read_text(encoding="utf-8"):
        parser.error("技能名称与安装包不一致")
    dest.mkdir(parents=True, exist_ok=False)
    try:
        for item in entries:
            path = dest / item
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / item, path)
    except Exception:
        print("安装中断，请检查新建目录", dest)
        raise
    print(f"已安装到 {dest}。请在新会话中使用 $resolve-roadtest。")


if __name__ == "__main__":
    main()
