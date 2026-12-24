"""Time a rowcheck command and report rows per second and peak memory.

    python scripts/bench.py profile big.csv
    python scripts/bench.py check big.csv --rules rules.toml

The command runs in a child process; peak memory is the child's maximum
resident set size as reported by the operating system (POSIX only).
"""

from __future__ import annotations

import os
import platform
import subprocess  # nosec B404 - runs this project's own CLI with a fixed argument list
import sys
import time


def count_rows(path: str) -> int:
    from rowcheck.reader import open_reader

    with open_reader(path) as reader:
        for _ in reader.chunks():
            pass
        return reader.rows


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        import resource
    except ImportError:
        print("peak memory needs the POSIX 'resource' module (not on Windows)", file=sys.stderr)
        return 2
    data = sys.argv[2]
    command = [sys.executable, "-m", "rowcheck", *sys.argv[1:]]
    load_before = os.getloadavg()[0]
    started = time.perf_counter()
    with open(os.devnull, "w", encoding="utf-8") as sink:
        code = subprocess.run(command, stdout=sink, check=False).returncode  # nosec B603
    elapsed = time.perf_counter() - started
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    peak_mb = peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024
    load_after = os.getloadavg()[0]
    rows = count_rows(data)
    size = os.path.getsize(data)
    print(f"command      : rowcheck {' '.join(sys.argv[1:])}")
    print(f"exit code    : {code}")
    print(f"machine      : {platform.platform()}, {platform.machine()}, {os.cpu_count()} CPUs")
    print(f"python       : {platform.python_version()}")
    print(f"load average : {load_before:.1f} before, {load_after:.1f} after (1 minute)")
    print(f"file         : {size / 1e9:.2f} GB, {rows:,} rows")
    print(f"wall time    : {elapsed:.1f} s")
    print(f"throughput   : {rows / elapsed:,.0f} rows/s, {size / 1e6 / elapsed:.1f} MB/s")
    print(f"peak memory  : {peak_mb:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
