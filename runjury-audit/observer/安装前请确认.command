#!/bin/zsh
set -eu
cd -- "${0:A:h}"
cat README.md
printf '\n只在你本人有权分享这台 Mac 的用量统计并同意自动回传时继续。\n'
python3 -I -B install.py
