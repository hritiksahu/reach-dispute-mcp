#!/usr/bin/env python3
"""Flip the reach-dispute MCP server between fixtures and dev DynamoDB.

The data source is read once at process launch, so editing config is only half
the job — the host has to be restarted. This script does the edit safely and
tells you what still needs doing.

    ./switch-source.py                    show what each client is set to
    ./switch-source.py fixtures           point Claude Desktop at fixtures
    ./switch-source.py dev                point Claude Desktop at dev DynamoDB
    ./switch-source.py dev --code         also update Claude Code
    ./switch-source.py dev --verify       smoke-test the source after writing

Why 'dev' needs more than one variable: Claude Desktop launches MCP servers
without your shell, so HOME can be unset and boto3 then fails to find
~/.aws/*. Pinning HOME and both AWS file paths makes credential discovery
independent of how the host spawns the process. Fixtures need none of it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HOME = Path.home()
SERVER_KEY = "reach-dispute"

CLIENTS = {
    "desktop": HOME / "Library/Application Support/Claude/claude_desktop_config.json",
    "code": HOME / ".claude.json",
}

REPO = Path(__file__).resolve().parent
VENV_PY = REPO / ".venv/bin/python"


def env_for(source: str) -> dict[str, str]:
    if source == "fixtures":
        # No network, no credential. Anything else here would be dead config
        # implying otherwise.
        return {"REACH_DATA_SOURCE": "fixtures", "HOME": str(HOME)}
    return {
        "REACH_DATA_SOURCE": "dev",
        "REACH_AWS_PROFILE": "reach-mediacom-dev",
        "REACH_AWS_REGION": "us-east-1",
        "HOME": str(HOME),
        "AWS_CONFIG_FILE": str(HOME / ".aws/config"),
        "AWS_SHARED_CREDENTIALS_FILE": str(HOME / ".aws/credentials"),
    }


def load(path: Path) -> dict:
    with path.open() as fh:
        return json.load(fh)


def current_source(path: Path) -> str:
    """What this client is set to, or a reason it can't be read."""
    if not path.exists():
        return "no config file"
    try:
        cfg = load(path)
    except json.JSONDecodeError as exc:
        return f"config is not valid JSON ({exc.msg})"
    entry = cfg.get("mcpServers", {}).get(SERVER_KEY)
    if entry is None:
        return f"{SERVER_KEY} not registered"
    return entry.get("env", {}).get("REACH_DATA_SOURCE", "unset (defaults to fixtures)")


def show() -> int:
    print("reach-dispute data source\n")
    for name, path in CLIENTS.items():
        print(f"  {name:<8} {current_source(path)}")
        print(f"           {path}")
    print("\nSwitch with:  ./switch-source.py <fixtures|dev> [--code] [--verify]")
    return 0


def write(name: str, path: Path, source: str) -> bool:
    """Update one client. Returns True if the file changed."""
    if not path.exists():
        print(f"  {name:<8} SKIP — no config at {path}")
        return False

    try:
        cfg = load(path)
    except json.JSONDecodeError as exc:
        print(f"  {name:<8} FAIL — config is not valid JSON: {exc}")
        return False

    entry = cfg.get("mcpServers", {}).get(SERVER_KEY)
    if entry is None:
        print(f"  {name:<8} SKIP — {SERVER_KEY} is not registered here")
        return False

    want = env_for(source)
    if entry.get("env") == want:
        print(f"  {name:<8} already on {source} — nothing to do")
        return False

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(path.name + f".bak-{stamp}")
    shutil.copy2(path, backup)

    was = entry.get("env", {}).get("REACH_DATA_SOURCE", "unset")
    entry["env"] = want

    # Write via a temp file in the same directory, then replace, so a crash
    # mid-write cannot leave a truncated config behind.
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    json.loads(tmp.read_text())  # parse before it becomes the real file
    tmp.replace(path)

    print(f"  {name:<8} {was} -> {source}")
    print(f"           backup: {backup.name}")
    return True


def verify(source: str) -> int:
    """Load the provider under exactly the env the host will use."""
    if not VENV_PY.exists():
        print(f"\nverify: SKIP — no interpreter at {VENV_PY}")
        return 0

    code = (
        "import sys; sys.path.insert(0, %r)\n"
        "from data.provider import load_provider\n"
        "print('provider:', load_provider().name)\n" % str(REPO)
    )
    result = subprocess.run(
        [str(VENV_PY), "-c", code],
        env=env_for(source),          # stripped, like the host does it
        capture_output=True,
        text=True,
        timeout=60,
    )
    print("\nverify (stripped env, as the host launches it):")
    for line in (result.stdout + result.stderr).strip().splitlines():
        print(f"  {line}")
    if result.returncode != 0:
        print("\n  FAILED. On dev this is usually expired credentials —")
        print("  re-paste them into ~/.aws/credentials, then run check_dynamo.py")
    return result.returncode


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}

    unknown = flags - {"--code", "--verify"}
    if unknown:
        print(f"unknown flag(s): {', '.join(sorted(unknown))}")
        return 2

    if not args:
        return show()

    source = args[0].lower()
    if source not in ("fixtures", "dev"):
        print(f"unknown source {source!r} — use 'fixtures' or 'dev'")
        return 2

    targets = ["desktop"] + (["code"] if "--code" in flags else [])
    if "code" in targets:
        print("note: Claude Code rewrites ~/.claude.json while running; quit it "
              "first or your change may be overwritten.\n")

    print(f"switching to {source}\n")
    changed = [name for name in targets if write(name, CLIENTS[name], source)]

    rc = verify(source) if "--verify" in flags else 0

    if changed:
        hosts = " and ".join("Claude Desktop" if c == "desktop" else "Claude Code"
                             for c in changed)
        print(f"\nNow fully quit and relaunch {hosts} — ⌘Q, not the close button.")
        print("The env is read at launch, so until you do it is still on the old source.")
        if source == "fixtures":
            print("On fixtures, list_demo_customers works and no credential is needed.")
        else:
            print("On dev, list_demo_customers goes quiet — that is expected.")
            print("Confirm credentials first:  .venv/bin/python check_dynamo.py")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
