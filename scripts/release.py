"""Deploy an already-built image in an existing Compose stack, or smoke-test in isolation."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]


def docker(*args, env=None):
    return subprocess.check_output(
        ["docker", *args], cwd=ROOT, text=True, env=env
    ).strip()


def smoke(image):
    name = "goclip-smoke-" + uuid.uuid4().hex[:10]
    docker("run", "-d", "--name", name, "-p", "127.0.0.1::8080", image)
    try:
        address = "http://" + docker("port", name, "8080/tcp")
        for _ in range(40):
            try:
                with urllib.request.urlopen(address + "/readyz", timeout=2) as r:
                    if json.load(r)["status"] == "ready":
                        break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("Readiness timeout")
        with urllib.request.urlopen(address + "/api/v1/feed", timeout=5) as r:
            if not isinstance(json.load(r)["items"], list):
                raise RuntimeError("Invalid feed")
    finally:
        docker("rm", "-f", "-v", name)


def apply(image):
    env = dict(os.environ, GOCLIP_IMAGE=image)
    compose = [
        "compose",
        "-f",
        "deployments/docker-compose.yml",
        "-f",
        "deployments/release.yml",
    ]
    docker(
        *compose,
        "up",
        "--no-build",
        "--pull",
        "never",
        "-d",
        "--wait",
        "--wait-timeout",
        "180",
        "api",
        "worker",
        env=env,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["smoke", "deploy", "rollback"])
    p.add_argument("image", nargs="?")
    args = p.parse_args()
    if args.action != "rollback" and (not args.image or args.image.startswith("-")):
        p.error("Provide a local image tag")
    if args.action == "smoke":
        return smoke(args.image)
    state = ROOT / ".goclip/release.json"
    history = json.loads(state.read_text()) if state.exists() else {}
    target = history.get("previous") if args.action == "rollback" else args.image
    if not target:
        p.error("No previous release recorded")
    digest = docker("image", "inspect", "--format", "{{.Id}}", target)
    image = "goclip:release-" + digest.split(":")[1][:16]
    docker("tag", digest, image)
    smoke(image)
    current = history.get("current")
    if image == current:
        return
    try:
        apply(image)
    except subprocess.CalledProcessError:
        if current:
            apply(current)
        raise
    state.parent.mkdir(parents=True, exist_ok=True)
    tmp = state.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(current=image, previous=current)))
    tmp.replace(state)


if __name__ == "__main__":
    main()
