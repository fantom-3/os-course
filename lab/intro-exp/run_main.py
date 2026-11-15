import csv
import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

N = 30
CORE = 1
ITERATIONS = 1
EXPECTED = "OK (436905 nodes processed)"

BASE = Path(__file__).resolve().parent
os.chdir(BASE)

if os.geteuid() == 0:
    raise SystemExit("Run this script WITHOUT sudo.")

if CORE not in os.sched_getaffinity(0):
    raise SystemExit(f"CPU {CORE} is unavailable.")

configs = [
    ("read-seq", "graph_traverse", "graph-seq.bin"),
    ("read-rand", "graph_traverse", "graph-rand.bin"),
    ("mmap-seq", "graph_traverse_mmap", "graph-seq.bin"),
    ("mmap-rand", "graph_traverse_mmap", "graph-rand.bin"),
]

inputs = [
    Path("out/graph_traverse"),
    Path("out/graph_traverse_mmap"),
    Path("graph-seq.bin"),
    Path("graph-rand.bin"),
]

for path in inputs:
    if not path.is_file():
        raise SystemExit(f"Missing file: {path}")

for name in ("graph-seq.bin", "graph-rand.bin"):
    if Path(name).stat().st_size != 10485760:
        raise SystemExit(f"Unexpected graph size: {name}")

stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
output = BASE / "results" / f"main-{stamp}"
output.mkdir(parents=True)
shutil.copy2(__file__, output / "collector.py")

env = os.environ.copy()
env["LC_ALL"] = "C"

metadata = {
    "platform": platform.platform(),
    "python": sys.version,
    "workdir": str(BASE),
    "N": N,
    "cpu": CORE,
    "iterations": ITERATIONS,
    "mode": "read",
    "flags": ["--no-cache"],
    "cache_policy": "sync + guest drop_caches=3 before each run",
    "order": "forward on odd rounds, reversed on even rounds",
    "warmups_discarded": 0,
    "automatic_outlier_removal": False,
    "timer": str(time.get_clock_info("perf_counter")),
    "sha256": {
        str(path): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in inputs
    },
}
(output / "metadata.json").write_text(
    json.dumps(metadata, indent=2), encoding="utf-8"
)

def snapshot(name):
    with (output / name).open("w") as log:
        for command in (
            ["uname", "-a"],
            ["uptime"],
            ["free", "-h"],
            ["top", "-b", "-n", "1"],
        ):
            log.write("$ " + shlex.join(command) + "\n")
            log.flush()
            subprocess.run(
                command, stdout=log, stderr=subprocess.STDOUT,
                env=env, check=True,
            )

def clear_cache():
    subprocess.run(["sync"], check=True)
    subprocess.run(
        ["sudo", "tee", "/proc/sys/vm/drop_caches"],
        input="3\n", text=True,
        stdout=subprocess.DEVNULL, check=True,
    )

print(f"Results directory: {output}", flush=True)
snapshot("system-before.txt")

fields = [
    "timestamp", "round", "position", "series",
    "program", "graph", "cpu", "iterations",
    "mode", "no_cache", "wall_s",
    "exit_code", "success", "command",
]

with (output / "measurements.csv").open("w", newline="") as csv_file:
    writer = csv.writer(csv_file)
    writer.writerow(fields)
    csv_file.flush()

    for round_id in range(1, N + 1):
        order = configs if round_id % 2 else list(reversed(configs))

        for position, (series, program, graph) in enumerate(order, 1):
            clear_cache()

            command = [
                "taskset", "-c", str(CORE),
                str(BASE / "out" / program),
                "--no-cache", str(ITERATIONS),
                str(BASE / graph),
            ]
            log_path = output / f"{round_id:02d}-{series}.txt"
            timestamp = datetime.now().astimezone().isoformat()

            with log_path.open("w") as log:
                start = time.perf_counter_ns()
                result = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    env=env,
                )
                elapsed_ns = time.perf_counter_ns() - start

            wall_s = elapsed_ns / 1_000_000_000
            success = (
                result.returncode == 0
                and EXPECTED in log_path.read_text()
            )

            writer.writerow([
                timestamp, round_id, position, series,
                program, graph, CORE, ITERATIONS,
                "read", True, f"{wall_s:.9f}",
                result.returncode, success, shlex.join(command),
            ])
            csv_file.flush()

            print(
                f"[{round_id}/{N}] {series}: "
                f"{wall_s:.6f} s, success={success}",
                flush=True,
            )

            if not success:
                raise SystemExit(f"Failed run. See {log_path}")

snapshot("system-after.txt")
print(f"Completed. CSV: {output / 'measurements.csv'}")
