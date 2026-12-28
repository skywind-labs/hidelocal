"""Single entry point for the portable onedir build.

No arguments opens the local workbench. A CLI subcommand (for example ``mask``
or ``rules preview``) invokes the same ``docmask`` CLI. Use ``gui`` to pass
launcher options such as ``--port`` or ``--no-open`` explicitly.
"""

from __future__ import annotations

import sys
from pathlib import Path


def _bootstrap_source_tree() -> None:
    if getattr(sys, "frozen", False):
        return
    app_dir = Path(__file__).resolve().parents[1]
    for path in (app_dir / "src", app_dir):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))


def main() -> int:
    _bootstrap_source_tree()
    args = sys.argv[1:]
    if not args:
        import launcher

        return launcher.main([])
    if args[0] == "gui":
        import launcher

        return launcher.main(args[1:])
    if args[0] == "__office_worker__":
        # 内部模式：legacy.py 通过 sys.executable 启动短生命周期 Office COM 子进程。
        from offline_mask.engines import legacy_worker

        sys.argv = [sys.argv[0], *args[1:]]
        return legacy_worker.main()
    from offline_mask.cli import main as cli_main

    return cli_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
