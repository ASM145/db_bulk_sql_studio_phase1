import subprocess
import sys


result = subprocess.run(
    [sys.executable, "-m", "coverage", "run", "-m", "unittest", "discover", "-s", "tests", "-v"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)
print(result.stdout, end="")
if result.returncode:
    tail = "\n".join(result.stdout.splitlines()[-35:])
    escaped = tail.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::error::{escaped}")
raise SystemExit(result.returncode)
