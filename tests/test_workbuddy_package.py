"""Check the marketplace metadata and replay a result from an unpacked ZIP."""
import subprocess
import sys
from zipfile import ZipFile

import pytest
import yaml

from scripts.package_workbuddy import SKILL, build


def test_publish_and_replay(tmp_path, monkeypatch):
    for key in ("SGEO_PROJECT_ROOT", "SGEO_API_BASE", "SGEO_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    source = (SKILL / "SKILL.md").read_bytes()
    package = build("1.2.3", "Test Author", tmp_path)
    assert (SKILL / "SKILL.md").read_bytes() == source
    with ZipFile(package) as z:
        assert z.testzip() is None
        assert all(path.startswith(("audit-sgeo/assets/", "audit-sgeo/references/",
                                    "audit-sgeo/scripts/")) or path == "audit-sgeo/SKILL.md"
                   for path in z.namelist())
        assert not any(".env" in path or "__pycache__" in path for path in z.namelist())
        _, header, body = z.read("audit-sgeo/SKILL.md").decode().split("---\n", 2)
        metadata = yaml.safe_load(header)
        assert metadata["name"] == "audit-sgeo" and metadata["author"] == "Test Author"
        assert metadata["version"] == "1.2.3"
        for key in ("display_name", "display_name_en", "description", "description_zh", "description_en"):
            assert metadata[key].strip()
        assert body == source.decode().split("---\n", 2)[2]
        z.extractall(tmp_path)

    def run(skill, *args):
        subprocess.run([sys.executable, "-B", str(skill / "scripts/run.py"), *args],
                       cwd=tmp_path, check=True, timeout=30)

    run(SKILL, "--demo", "--out", "original")
    run(tmp_path / SKILL.name, "--input", "original/sgeo.json", "--out", "standalone")
    for name in ("report.html", "radar.svg", "sgeo.json"):
        assert (tmp_path / "standalone" / name).read_bytes() == (tmp_path / "original" / name).read_bytes()
    with ZipFile(tmp_path / "standalone/issues.xlsx") as z:
        assert "xl/charts/chart1.xml" in z.namelist()


@pytest.mark.parametrize("version", ["", "1.0", "../1.2.3", "1.01.0", "v1.0.0"])
def test_reject_invalid_version(version, tmp_path):
    with pytest.raises(ValueError, match="版本号"):
        build(version, "Test Author", tmp_path)
    assert not list(tmp_path.iterdir())
