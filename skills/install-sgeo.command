#!/bin/bash
# Install the same project folder in both hosts without replacing existing skills.
set -eu
here="$(cd "$(dirname "$0")" && pwd -P)"
source_dir="$here/audit-sgeo"
test -f "$source_dir/SKILL.md" && test -f "$source_dir/scripts/run.py" || {
    echo "没有找到完整的 audit-sgeo 文件夹。"
    exit 1
}
result=0
for target in "$HOME/.agents/skills" "$HOME/.workbuddy/skills"; do
    entry="$target/audit-sgeo"
    if [ -L "$entry" ] && [ "$(readlink "$entry")" = "$source_dir" ]; then
        echo "已连接 $entry"
    elif [ -e "$entry" ] || [ -L "$entry" ]; then
        echo "保留已有目录 ${entry}，请先核对版本。"
        result=1
    elif mkdir -p "$target" && ln -s "$source_dir" "$entry"; then
        echo "已安装 $entry"
    else
        echo "无法写入 ${target}，仍可从项目直接使用。"
        result=1
    fi
done
exit "$result"
