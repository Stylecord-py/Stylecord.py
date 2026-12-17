from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest


class TeeStream:
    def __init__(self, primary, log_file) -> None:
        self._primary = primary
        self._log_file = log_file
        self.encoding = getattr(primary, "encoding", "utf-8")

    def write(self, data: str) -> int:
        self._primary.write(data)
        self._log_file.write(data)
        return len(data)

    def flush(self) -> None:
        self._primary.flush()
        self._log_file.flush()

    def isatty(self) -> bool:
        return bool(getattr(self._primary, "isatty", lambda: False)())

    def __getattr__(self, name: str):
        return getattr(self._primary, name)


def main(argv: list[str] | None = None) -> int:
    log_dir = Path("logs/pytest-logs")
    log_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = log_dir / f"pytest-{timestamp}.log"
    latest_log_path = log_dir / "pytest.log"
    junit_path = log_dir / "report.xml"

    args = list(sys.argv[1:] if argv is None else argv)
    if not any(arg.startswith("--junitxml") for arg in args):
        args.append(f"--junitxml={junit_path}")

    with open(log_path, "w", encoding="utf-8") as log_file:
        out_tee = TeeStream(sys.stdout, log_file)
        err_tee = TeeStream(sys.stderr, log_file)

        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out_tee, err_tee
        try:
            exit_code = int(pytest.main(args))
        finally:
            sys.stdout, sys.stderr = old_stdout, old_stderr

    latest_log_path.write_text(log_path.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"\nLog saved in: {log_path} (and {latest_log_path})")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())