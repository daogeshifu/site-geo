"""Build the public desktop plugin and an independently installed site-geo client."""
from __future__ import annotations

import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "codex-plugin"
SHARED = ROOT / "skills/audit-sgeo"
MARKET = "dtcpack-local"
REPORT_FILES = (
    "assets/report.css", "assets/report.html", "assets/report.js",
    "references/rules.csv", "scripts/audit_reports.py", "scripts/report.py",
    "scripts/site_report.py", "scripts/web_report.py", "scripts/workbook.py",
)
LAUNCHER = b'''#!/bin/sh
set -eu
client=$(CDPATH='' cd "$(dirname "$0")/.." && pwd -P)
exec python3 -B "$client/scripts/run.py" "$@"
'''


def read(root: Path, name: str) -> bytes:
    path = root / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing or linked input {name}")
    return path.read_bytes()


def document(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def write_zip(destination, files):
    with ZipFile(destination, "w") as archive:
        for name, blob in sorted(files.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = (0o100755 if name.endswith("bin/dtcpack-audit") else 0o100644) << 16
            archive.writestr(entry, blob, compress_type=ZIP_DEFLATED)
    return destination


def build(out: Path):
    manifest = json.loads(read(SOURCE, "plugin.json"))
    name, version = manifest["name"], manifest["version"]
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid plugin identity or version")
    reports = {file: read(SHARED, file) for file in REPORT_FILES}
    skill = {
        **reports, "SKILL.md": read(SOURCE, "SKILL.md"),
        "references/example.json": read(SOURCE, "example.json"),
        "references/setup.md": read(SOURCE, "setup.md"),
    }
    files = {".codex-plugin/plugin.json": document(manifest),
             "assets/radar.svg": read(SOURCE, "radar.svg"),
             **{f"skills/dtcpack-audit/{k}": v for k, v in skill.items()}}
    catalog = {"name": MARKET, "interface": {"displayName": "DTCPack"},
               "plugins": [{"name": name, "source": {"source": "local", "path": f"./plugins/{name}"},
                            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                            "category": manifest["interface"]["category"]}]}
    # Build an unpacked local marketplace for a clean Codex install test. Never
    # collect the ZIP from an existing working tree or a user's local install.
    market = out.resolve() / "codex-marketplace"
    install = {".agents/plugins/marketplace.json": document(catalog),
               **{f"plugins/{name}/{k}": v for k, v in files.items()}}
    for rel, data in install.items():
        path = market / rel
        if path.resolve() != path:
            raise ValueError("Local marketplace must not contain linked paths")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    plugin_zip = write_zip(out / f"{name}-codex-v{version}.zip", files)

    # Authentication stays in the publisher's separate client. Never include
    # the CLI, server, debug output, .env or real reports in the public plugin.
    client = {**reports, "bin/dtcpack-audit": LAUNCHER,
              "scripts/run.py": read(SHARED, "scripts/run.py"), "scripts/demo.py": read(SHARED, "scripts/demo.py"),
              "README.md": read(SOURCE, "client.md")}
    client_zip = write_zip(out / f"dtcpack-client-v{version}.zip",
                           {"dtcpack-client/" + k: v for k, v in client.items()})
    return plugin_zip, client_zip, market


if __name__ == "__main__":
    for item in build(ROOT / "dist"):
        print(item)
