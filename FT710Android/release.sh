#!/usr/bin/env bash
# MRRC Modern Android 发布脚本：构建（手机版 + 车机版）→ 签名核对 → 站点上传 → 线上 SHA-256 复核
# 用法: ./release.sh [--version X.Y.Z] [--dry-run] [--skip-tests] [--apk-only]
#
# --apk-only（推荐，默认无副作用版）：只构建/签名/上传 APK 并线上复核；
#   不碰站点页面、不在站点仓库提交、不跑全站 deploy.sh。
#   2026-10-05 教训：全站 deploy 与另一条（Windows/macOS）发布波共用同一站点树，
#   从本站 checkout 部署会把对方卡片回退。Android 只该管自己的 APK。
# 默认（无 --apk-only）：沿用 v1.0/v1.1 的"页面卡片 + 全站部署"行为；只有在你确认
#   当前没有并发的另一条发布时才用。
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
WEBSITE_DIR="${WEBSITE_DIR:-$HOME/HAM/website/mrrc_modern}"
REMOTE_USER="cheenle"
REMOTE_HOST="www.vlsc.net"
REMOTE_DOWNLOADS="/var/www/vlsc.net/mrrc_modern/downloads"

VERSION=""; DRY_RUN=0; SKIP_TESTS=0; APK_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --skip-tests) SKIP_TESTS=1; shift ;;
    --apk-only) APK_ONLY=1; shift ;;
    *) echo "unknown arg: $1"; exit 2 ;;
  esac
done

: "${JAVA_HOME:=$(/usr/libexec/java_home -v 17)}"; export JAVA_HOME
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
[ -d "$ANDROID_HOME" ] || { echo "ANDROID_HOME not found"; exit 1; }
[ -f "$APP_DIR/keystore.properties" ] || { echo "keystore.properties missing (BUILD_GUIDE.md)"; exit 1; }
if [ "$APK_ONLY" = 0 ]; then
  [ -d "$WEBSITE_DIR" ] || { echo "website dir not found: $WEBSITE_DIR"; exit 1; }
fi

if [ -z "$VERSION" ]; then
  VERSION=$(grep -oE 'versionName = "[0-9]+\.[0-9]+\.[0-9]+"' "$APP_DIR/app/build.gradle.kts" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)
fi
[ -n "$VERSION" ] || { echo "cannot determine version"; exit 1; }
echo "== MRRC Modern Android v$VERSION =="

cd "$APP_DIR"
if [ "$SKIP_TESTS" = 1 ]; then ./gradlew lintDebug lintCar assembleRelease assembleCar; else ./gradlew test lintDebug lintCar assembleRelease assembleCar; fi

APK="$APP_DIR/app/build/outputs/apk/release/app-release.apk"
[ -f "$APK" ] || { echo "APK missing: $APK"; exit 1; }

APKSIGNER="$ANDROID_HOME/build-tools/35.0.0/apksigner"
[ -x "$APKSIGNER" ] || APKSIGNER=$(find "$ANDROID_HOME/build-tools" -name apksigner | sort | tail -1)
echo "-- signature --"; "$APKSIGNER" verify --print-certs "$APK" | head -6

VERSIONED="MRRC-Modern-v${VERSION}-Android.apk"
STABLE="MRRC-Modern-Android.apk"
mkdir -p "$APP_DIR/dist"
cp "$APK" "$APP_DIR/dist/$VERSIONED"
cp "$APK" "$APP_DIR/dist/$STABLE"
SIZE=$(stat -f%z "$APP_DIR/dist/$VERSIONED")
SHA=$(shasum -a 256 "$APP_DIR/dist/$VERSIONED" | awk '{print $1}')
echo "-- artifact: $VERSIONED · $SIZE bytes · $SHA --"

# 车机版（MRRC 车机版，独立包名 com.hamradio.ft710android.car）：同一版本号单独构建/上传/复核
CAR_APK="$APP_DIR/app/build/outputs/apk/car/app-car.apk"
[ -f "$CAR_APK" ] || { echo "car APK missing: $CAR_APK"; exit 1; }
echo "-- car signature --"; "$APKSIGNER" verify --print-certs "$CAR_APK" | head -6
CAR_VERSIONED="MRRC-Car-v${VERSION}-Android.apk"
CAR_STABLE="MRRC-Car-Android.apk"
cp "$CAR_APK" "$APP_DIR/dist/$CAR_VERSIONED"
cp "$CAR_APK" "$APP_DIR/dist/$CAR_STABLE"
CAR_SIZE=$(stat -f%z "$APP_DIR/dist/$CAR_VERSIONED")
CAR_SHA=$(shasum -a 256 "$APP_DIR/dist/$CAR_VERSIONED" | awk '{print $1}')
echo "-- car artifact: $CAR_VERSIONED · $CAR_SIZE bytes · $CAR_SHA --"

if [ "$APK_ONLY" = 1 ]; then
  echo "-- apk-only: 跳过页面卡片与站点提交（不改共享站点树）--"
else
  mkdir -p "$WEBSITE_DIR/downloads"
  cp "$APP_DIR/dist/$VERSIONED" "$WEBSITE_DIR/downloads/$VERSIONED"
  cp "$APP_DIR/dist/$STABLE" "$WEBSITE_DIR/downloads/$STABLE"
  cp "$APP_DIR/dist/$CAR_VERSIONED" "$WEBSITE_DIR/downloads/$CAR_VERSIONED"
  cp "$APP_DIR/dist/$CAR_STABLE" "$WEBSITE_DIR/downloads/$CAR_STABLE"
fi

update_block() {  # $1=页面文件 $2=下载链接前缀 $3=语言(zh|en)
  python3 - "$1" "$2" "$3" "$VERSION" "$SIZE" "$SHA" <<'PY'
import os
import re, sys
page, prefix, lang, version, size, sha = sys.argv[1:7]
html = open(page, encoding="utf-8").read()
mb = f"{int(size) / 1048576:.1f} MB"
if lang == "zh":
    label = f"下载 APK v{version}（Android 8.0+）"
    note = (f"MRRC-Modern-v{version}-Android.apk · {mb} · SHA-256 <code>{sha}</code><br>"
            "安装：系统设置允许「安装未知应用」后点开 APK。")
else:
    label = f"Download APK v{version} (Android 8.0+)"
    note = (f"MRRC-Modern-v{version}-Android.apk · {mb} · SHA-256 <code>{sha}</code><br>"
            "Install: allow “install unknown apps”, then open the APK.")
# 可选的本版额外提醒（同 publish-card.sh：换签名密钥这类只对这一版成立的告知）
extra = os.environ.get("CARD_NOTE_ZH" if lang == "zh" else "CARD_NOTE_EN", "").strip()
if extra:
    note = note + "<br>" + extra
block = (
    "<!-- android-download:start -->\n"
    f'<p><a class="btn btn-primary btn-large" href="{prefix}MRRC-Modern-Android.apk">'
    f"{label}</a></p>\n"
    f'<p style="color: var(--scope-text-muted); font-size: 0.85rem; margin-top: .5rem;">'
    f"{note}</p>\n"
    "<!-- android-download:end -->"
)
pattern = re.compile(r"<!-- android-download:start -->.*?<!-- android-download:end -->", re.S)
if not pattern.search(html):
    sys.exit(f"marker block not found in {page}")
html = pattern.sub(block, html)

# 车机版独立下载卡（若页面带 <!-- android-car-download --> 标记块）
car_size = os.environ.get("CAR_SIZE", "")
car_sha = os.environ.get("CAR_SHA", "")
car_fn = os.environ.get("CAR_VERSIONED", "")
if car_size and car_sha and car_fn:
    mb_car = f"{int(car_size) / 1048576:.1f} MB"
    if lang == "zh":
        car_label = f"下载车机版 APK v{version}（Android 8.0+）"
        car_note = (f"{car_fn} · {mb_car} · SHA-256 <code>{car_sha}</code><br>"
                    "独立应用（与手机版共存）；安装：系统设置允许「安装未知应用」后点开 APK。")
    else:
        car_label = f"Download Car Edition APK v{version} (Android 8.0+)"
        car_note = (f"{car_fn} · {mb_car} · SHA-256 <code>{car_sha}</code><br>"
                    "Install: allow “install unknown apps”, then open the APK. Separate app — installs alongside the phone client.")
    car_block = (
        "<!-- android-car-download:start -->\n"
        f'<p><a class="btn btn-primary btn-large" href="{prefix}MRRC-Car-Android.apk">{car_label}</a></p>\n'
        f'<p style="color: var(--scope-text-muted); font-size: 0.85rem; margin-top: .5rem;">{car_note}</p>\n'
        "<!-- android-car-download:end -->"
    )
    carpat = re.compile(r"<!-- android-car-download:start -->.*?<!-- android-car-download:end -->", re.S)
    if carpat.search(html):
        html = carpat.sub(lambda _: car_block, html)

# 顶部 hero 里的安卓按钮版本文字：它没有 marker，历史上忘了跟着版本走
# （2026-10-03 实测：链接已指 1.0.1，按钮上还写着 v1.0.0）。找不到就直接失败，
# 免得又一次静默残留旧版本号。
hero = re.compile(r'(<i class="fab fa-android"></i>\s*[^<]*?v)\d+\.\d+\.\d+')
if not hero.search(html):
    sys.exit(f"hero android button not found in {page}")
html = hero.sub(lambda m: m.group(1) + version, html)
open(page, "w", encoding="utf-8").write(html)
print(f"updated {page}")
PY
}
if [ "$APK_ONLY" = 0 ]; then
  export CAR_SIZE CAR_SHA CAR_VERSIONED
  update_block "$WEBSITE_DIR/zh/index.html" "../downloads/" zh
  update_block "$WEBSITE_DIR/index.html" "downloads/" en

  if git -C "$WEBSITE_DIR" diff --quiet -- zh/index.html index.html; then :; else
    git -C "$WEBSITE_DIR" add zh/index.html index.html
    git -C "$WEBSITE_DIR" commit -m "site(mrrc_modern): Android APK v$VERSION download card"
  fi
fi

if [ "$DRY_RUN" = 1 ]; then echo "-- dry run: 跳过上传 / 部署 / 线上复核 --"; exit 0; fi

scp "$APP_DIR/dist/$VERSIONED" "$APP_DIR/dist/$STABLE" "$APP_DIR/dist/$CAR_VERSIONED" "$APP_DIR/dist/$CAR_STABLE" "$REMOTE_USER@$REMOTE_HOST:~/"
ssh "$REMOTE_USER@$REMOTE_HOST" "sudo mv ~/$VERSIONED ~/$STABLE ~/$CAR_VERSIONED ~/$CAR_STABLE $REMOTE_DOWNLOADS/ && sudo chown www-data:www-data $REMOTE_DOWNLOADS/$VERSIONED $REMOTE_DOWNLOADS/$STABLE $REMOTE_DOWNLOADS/$CAR_VERSIONED $REMOTE_DOWNLOADS/$CAR_STABLE && sudo chmod 644 $REMOTE_DOWNLOADS/$VERSIONED $REMOTE_DOWNLOADS/$STABLE $REMOTE_DOWNLOADS/$CAR_VERSIONED $REMOTE_DOWNLOADS/$CAR_STABLE"
if [ "$APK_ONLY" = 1 ]; then
  echo "-- apk-only: 不跑站点 deploy.sh（页面卡片由发布协调方处理）--"
else
  printf 'y\n' | "$WEBSITE_DIR/deploy.sh"
fi

REMOTE_SHA=$(ssh "$REMOTE_USER@$REMOTE_HOST" "sha256sum $REMOTE_DOWNLOADS/$VERSIONED" | awk '{print $1}')
[ "$REMOTE_SHA" = "$SHA" ] || { echo "SHA mismatch: local=$SHA remote=$REMOTE_SHA"; exit 1; }
curl -fsSI "https://$REMOTE_HOST/mrrc_modern/downloads/$VERSIONED" | head -3
TMP=$(mktemp -d)/"$VERSIONED"
curl -fsS -o "$TMP" "https://$REMOTE_HOST/mrrc_modern/downloads/$VERSIONED"
[ "$(shasum -a 256 "$TMP" | awk '{print $1}')" = "$SHA" ] || { echo "downloaded file hash mismatch"; exit 1; }
CAR_REMOTE_SHA=$(ssh "$REMOTE_USER@$REMOTE_HOST" "sha256sum $REMOTE_DOWNLOADS/$CAR_VERSIONED" | awk '{print $1}')
[ "$CAR_REMOTE_SHA" = "$CAR_SHA" ] || { echo "Car SHA mismatch: local=$CAR_SHA remote=$CAR_REMOTE_SHA"; exit 1; }
curl -fsSI "https://$REMOTE_HOST/mrrc_modern/downloads/$CAR_VERSIONED" | head -3
TMP_CAR=$(mktemp -d)/"$CAR_VERSIONED"
curl -fsS -o "$TMP_CAR" "https://$REMOTE_HOST/mrrc_modern/downloads/$CAR_VERSIONED"
[ "$(shasum -a 256 "$TMP_CAR" | awk '{print $1}')" = "$CAR_SHA" ] || { echo "downloaded car file hash mismatch"; exit 1; }
echo "== v$VERSION (phone + car) published & verified =="
