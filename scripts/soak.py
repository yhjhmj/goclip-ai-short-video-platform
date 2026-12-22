"""Run a complete isolated soak and tear down only the lab started here."""

import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
compose = ["docker", "compose", "-p", "goclip_lab_py", "-f", "deployments/lab.yml"]


def run(*args):
    subprocess.run(args, cwd=root, check=True)


if __name__ == "__main__":
    run(*compose, "up", "-d", "--wait")
    try:
        run(sys.executable, "scripts/seed.py")
        run(sys.executable, "scripts/mixed.py", "--output", "soak")
    finally:
        run(*compose, "down")
