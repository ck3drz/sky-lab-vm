#!/usr/bin/env python3
"""Установка навыка vm-use и его скрипта в Multitool/совместимую папку навыков."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL_SRC = REPO / "skills" / "vm-use"
SCRIPT_SRC = REPO / "scripts" / "vm_use.py"
DEFAULT_TARGET = Path.home() / ".config" / "gigatool" / "skills" / "vm-use"


def main():
    parser = argparse.ArgumentParser(description="Установить навык vm-use из репозитория sky-lab-vm")
    parser.add_argument(
        "--target",
        default=str(DEFAULT_TARGET),
        help="папка навыка (по умолчанию ~/.config/gigatool/skills/vm-use)",
    )
    args = parser.parse_args()
    target = Path(args.target).expanduser()
    (target / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SKILL_SRC / "SKILL.md", target / "SKILL.md")
    shutil.copyfile(SCRIPT_SRC, target / "scripts" / "vm_use.py")
    try:
        (target / "scripts" / "vm_use.py").chmod(0o755)
    except OSError:
        pass
    print(
        json.dumps(
            {
                "ok": True,
                "skill": str(target / "SKILL.md"),
                "script": str(target / "scripts" / "vm_use.py"),
                "note": "Перезапусти Мультитул или другой агент, чтобы навык появился в списке.",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
