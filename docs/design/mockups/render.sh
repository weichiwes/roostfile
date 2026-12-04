#!/bin/sh
# 把设计稿渲染成 1280x800 PNG：sh render.sh [page ...]
cd "$(dirname "$0")"
for p in ${@:-home kaoyan-sprint timeline-empty}; do for t in light dark; do
  google-chrome --headless=new --no-sandbox --disable-gpu --hide-scrollbars --allow-file-access-from-files \
    --window-size=1280,800 --force-device-scale-factor=1 --virtual-time-budget=2000 \
    --screenshot="$PWD/$p-$t.png" "file://$PWD/$p.html?theme=$t" >/dev/null 2>&1
done; done; ls -la *.png
