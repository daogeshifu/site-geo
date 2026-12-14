"""Build the WorkBuddy marketplace ZIP without changing the local Codex skill."""
import argparse
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "audit-sgeo"
FILES = (
    "references/rules.csv",
    "assets/report.html", "assets/report.css", "assets/report.js",
    "scripts/run.py", "scripts/audit_reports.py", "scripts/report.py", "scripts/web_report.py",
    "scripts/workbook.py", "scripts/demo.py", "scripts/site_report.py",
)


def manifest(version, author):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("请使用三段式版本号，例如 1.1.0")
    if not author.strip() or not author.isprintable():
        raise ValueError("请填写单行作者名称")
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    header, separator, body = text.removeprefix("---\n").partition("\n---\n")
    data = yaml.safe_load(header)
    if not separator or not isinstance(data, dict) or data.get("name") != SKILL.name:
        raise ValueError("请检查 SKILL.md 的文件头和技能标识")
    if not isinstance(data.get("description"), str) or not data["description"].strip():
        raise ValueError("缺少技能描述 description")
    data.update(
        version=version,
        author=author.strip(),
        display_name="DTCPack 网站诊断",
        display_name_en="DTCPack Site Audit",
        description_zh="直连诊断服务，支持 SEO、GEO、SGEO 和同批三份报告。可续查任务、导出 HTML、Excel 和雷达图。在线诊断须配置服务地址及个人令牌。",
        description_en="Run SEO, GEO and SGEO audits on one sample, resume tasks and export HTML, Excel and radar charts. "
                       "Online audits require a configured service URL and a personal API token.",
    )
    metadata = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1024)
    return f"---\n{metadata}---\n{body}".encode("utf-8")


def build(version, author, output_dir):
    files = {"SKILL.md": manifest(version, author)}
    for filename in FILES:
        path = SKILL / filename
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"技能资源缺失或为软链接，无法打包 {filename}")
        files[filename] = path.read_bytes()
    output_dir.mkdir(parents=True, exist_ok=True)
    dest = output_dir / f"{SKILL.name}-workbuddy-v{version}.zip"
    with ZipFile(dest, "w") as archive:
        for name, content in files.items():
            info = ZipInfo(f"{SKILL.name}/{name}")
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, compress_type=ZIP_DEFLATED)
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="打包 audit-sgeo 用于 WorkBuddy 开放平台")
    parser.add_argument("--version", required=True, help="本次发布版本，例如 1.1.0")
    parser.add_argument("--author", default="daogeshifu", help="发布者名称，默认为项目仓库所有者")
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="ZIP 输出目录")
    args = parser.parse_args()
    try:
        print(build(args.version, args.author, args.out).resolve())
    except (ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))
