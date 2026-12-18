"""使用 PyInstaller 将 AniPlay 后端打包为桌面端可调用的独立目录。"""

import os
from pathlib import Path
import subprocess
import sys


def main() -> None:
    backend_dir = Path(__file__).resolve().parent
    worktree_dir = backend_dir.parent
    migrations_dir = backend_dir / "app" / "migrations"
    dist_dir = worktree_dir / "desktop" / "server-bin"
    work_dir = backend_dir / "build" / "pyinstaller"
    spec_dir = backend_dir / "build"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "aniplay-server",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--add-data",
        f"{migrations_dir}{os.pathsep}app/migrations",
        "--collect-submodules",
        "uvicorn",
        "--collect-submodules",
        "aiosqlite",
        "--collect-submodules",
        "feedparser",
        "aniplay_server.py",
    ]
    subprocess.run(cmd, cwd=backend_dir, check=True)


if __name__ == "__main__":
    main()
