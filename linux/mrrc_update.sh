#!/bin/bash -e
# Update MRRC Modern in place, without reflashing the image.
#
# Deliberately the smallest thing that works: fetch the tree, install whatever
# requirements.txt now needs, restart. There is no rollback, because there is no
# verified way to decide a rollback is warranted — upgrade_core.py's automatic
# path (slice 2) is explicitly not started, and inventing one here would be a
# second, untested state machine over the same files.
#
# The file list is not here either: the fetched tree carries
# packaging/common/stage-tree.sh, the one place the exclusion list lives, and
# this script calls it. Using the *fetched* copy is also the only version that is
# right — the release being installed is the one that knows what it ships.
#
# One deliberate behaviour change against the pre-2026-10-11 version: nothing is
# deleted any more. That version passed --delete to rsync, so a file dropped from
# the tree was also dropped on every box; de-duplicating the list does not get to
# smuggle that decision in with it. Removing stale files needs its own evaluation
# (design doc §4.4), so this updater only adds and overwrites for now.
set -euo pipefail

MRRC_HOME="${MRRC_HOME:-/opt/mrrc_modern}"
MRRC_USER="${MRRC_USER:-mrrc}"
SRC="${MRRC_UPDATE_SRC:-}" # git URL, or a local directory to rsync from
BRANCH="${MRRC_UPDATE_BRANCH:-main}"
CLONE=""

cleanup() {
	[ -n "$CLONE" ] && rm -rf "$CLONE"
	return 0
}
trap cleanup EXIT

[ -n "$SRC" ] || {
	echo "set MRRC_UPDATE_SRC to a git URL or a local directory" >&2
	exit 1
}

if [ -d "$SRC" ]; then
	# `cd … && pwd` rather than readlink -f: this runs on the device, the path
	# has to be absolute for rsync's root-anchored excludes to mean anything,
	# and a relative MRRC_UPDATE_SRC is the natural thing for an operator to
	# type when they are already standing in the tree.
	SRC_TREE="$(cd "$SRC" && pwd)"
	echo "==> updating from the local tree $SRC_TREE"
else
	echo "==> cloning $SRC ($BRANCH)"
	CLONE="$(mktemp -d)"
	SRC_TREE="$CLONE/tree"
	# The previous version ran `git -C "$MRRC_HOME" fetch`, and /opt/mrrc_modern
	# is not a git checkout — that branch could never have worked.
	git clone --depth 1 --branch "$BRANCH" "$SRC" "$SRC_TREE"
fi

STAGER="$SRC_TREE/packaging/common/stage-tree.sh"
[ -f "$STAGER" ] || {
	echo "mrrc-update: $SRC_TREE has no packaging/common/stage-tree.sh." >&2
	echo "That tree predates the 2026-10-11 packaging change, so this updater" >&2
	echo "cannot know which files it is supposed to install. Use $BRANCH or later." >&2
	exit 1
}

bash "$STAGER" "$SRC_TREE" "$MRRC_HOME"

# 属主要**在中间就改对**，而不是留到最后一行。stager 以 root 运行、并保留源树带来的
# 属主（git clone 是 root，tar 包是打包那台机器的 uid/gid），所以从这一步到脚本结束
# 之间的任何失败都会把 /opt/mrrc_modern 留在别人名下 —— 而 server.py 发现运行目录
# 不可写时会回落到 $HOME/.local/share/MRRC-Modern/：记忆频道读成空、授权令牌与录音
# 写去别处，界面上一切正常。2026-11-14 现场（W103D，升级途中被看门狗复位）就是这么丢的。
chown -R "$MRRC_USER:$MRRC_USER" "$MRRC_HOME" 2>/dev/null || \
	echo "WARNING: could not chown $MRRC_HOME to $MRRC_USER (runtime state may write elsewhere)" >&2

# 这份脚本自己也要更新。/usr/local/bin/mrrc-update 是**镜像构建时装下的副本**，不覆盖
# 它，一台盒子就永远用它出厂那天的升级器：2026-11-14 的 217 上装的是 10 月 12 日那份
# （72 行），于是 remote-mic 的 unit、resolv.conf 修复、box-helper 重启、FT8/SDR 重建
# 全都没执行，而升级报告"成功"。用 rename 而不是原地写：正在跑的 bash 还握着旧 inode。
if [ -f "$SRC_TREE/linux/mrrc_update.sh" ]; then
	cp "$SRC_TREE/linux/mrrc_update.sh" /usr/local/bin/.mrrc-update.new
	chmod 755 /usr/local/bin/.mrrc-update.new
	mv -f /usr/local/bin/.mrrc-update.new /usr/local/bin/mrrc-update
	echo "==> updater refreshed ($(grep -c '' /usr/local/bin/mrrc-update) lines)"
fi

# Profiles are deployment data under packaging/, which the stager excludes
# (the image builders install them through mrrc-service-layer.sh).  A source
# update still has to add a newly introduced model profile; otherwise the web
# UI can select it but `mrrc-radio list/use` cannot (SunSDR2 DX, 2026-11-08).
if [ -d "$SRC_TREE/packaging/common/profiles" ]; then
	mkdir -p "$MRRC_HOME/profiles"
	cp -a "$SRC_TREE"/packaging/common/profiles/*.env "$MRRC_HOME/profiles/"
	echo "==> radio profiles synced"
fi

echo "==> python dependencies"
"$MRRC_HOME/venv/bin/pip" install --upgrade -q -r "$MRRC_HOME/requirements.txt"

echo "==> FT8 DSP library (rebuild only when ft8/dsp changed)"
# ft8/dsp/build/ is a build product and excluded from the staged tree, so an
# update that changes the DSP sources would otherwise pair the new Python with
# the previous .so.  The ABI is hard-checked at load (an old library refuses to
# start, loudly), but anything short of an ABI bump would be a silent mismatch
# — and "the box silently runs two versions of one decoder" is exactly the
# failure docs/ft8-w103d-decode-perf-analysis.md §5 warned about.  build.sh
# stores a digest of its sources and returns immediately when nothing moved,
# so the common case costs milliseconds.
#
# Deliberately NOT fatal: images released before 1.27.0 have no compiler, and
# an update must not leave a working SSB box half-updated because its FT8
# toolchain is missing.  A real failure is reported and FT8 alone degrades.
echo "==> version stamp"
# 版本号必须跟着树走。它不写的话，热升级后的盒子会一直声称自己跑着旧版本 —— 诊断包
# 的 manifest、`/api/update/check` 的“当前版本”与 ☰ 菜单页脚读的都是这个文件，
# 于是「升级了但行为没变」这类报告根本无从分辨（2026-10-17 实测：1.25.5 的树被升到
# 1.28.1 之后，version.txt 仍然写着 1.25.5）。
#
# 取值与镜像构建同一条规则：CHANGELOG 顶部的第一个 `## [vX.Y.Z]`。它是 `[Unreleased]`
# 之后的第一条，也就是即将发/刚发的那个版本号。
# 三个来源，按可信度排：显式给的值 → 源树的 CHANGELOG → 源树的 version.txt。
# 第二个在**喂一棵已 stage 过的树**时不存在（`stage-tree.sh` 的 `/*.md` 排除），
# 而那是把本地目录当 MRRC_UPDATE_SRC 时最自然的做法 —— 2026-10-17 就这么吃过一次：
# 升级成功，版本号仍写 1.25.5。
if [ -n "${MRRC_UPDATE_VERSION:-}" ]; then
	version="$MRRC_UPDATE_VERSION"
elif [ -f "$SRC_TREE/packaging/common/version_of.sh" ]; then
	# 与 Pi 构建器、服务层同一份读法（spec 2026-10-27 §4.0）。用**取回来的**树里的
	# helper，和 stage-tree.sh 的理由一样：正在安装的这一版才知道该怎样读自己。
	version="$(sh "$SRC_TREE/packaging/common/version_of.sh" \
		"$SRC_TREE/CHANGELOG.md" 2>/dev/null || true)"
else
	version=""
fi
# staged 过的树没有 CHANGELOG.md（排除清单丢掉 /*.md），版本号只写在 version.txt 里 ——
# 这也是把本地目录当 MRRC_UPDATE_SRC 时最常见的形态。
if [ -z "$version" ] && [ -s "$SRC_TREE/version.txt" ]; then
	version="$(head -1 "$SRC_TREE/version.txt" | tr -d '[:space:]')"
fi
if [ -n "$version" ]; then
	printf '%s\n' "$version" >"$MRRC_HOME/version.txt"
	cp "$MRRC_HOME/version.txt" "$MRRC_HOME/VERSION"
	chown "$MRRC_USER:$MRRC_USER" "$MRRC_HOME/version.txt" "$MRRC_HOME/VERSION"
	echo "    $version"
else
	echo "WARNING: 源树里没有 CHANGELOG.md 的版本行；version.txt 仍是" \
		"$(cat "$MRRC_HOME/version.txt" 2>/dev/null || echo '?')，升级后的盒子会报错版本" >&2
fi

if ! bash "$MRRC_HOME/ft8/dsp/build.sh"; then
	echo "WARNING: the FT8 DSP library did not rebuild; FT8 mode will report" >&2
	echo "         a missing library until it is built. Everything else is fine." >&2
fi

# SDR: rebuild libsdr_dsp.so unconditionally — the rtlsdr radio backend
# demodulates through it and it is our own pure-C library — plus
# libsdr_api_shim.so when the SDRplay vendor API is installed. The vendor
# stack (libsdrplay_api + sdrplay_apiService + its udev rule and blacklist) is
# installed by the image build, not here — an update must not silently add a
# root daemon to a box that shipped without one. Failure is a warning, never a
# blocker.
if [ -f "$MRRC_HOME/sdr_dsp.c" ]; then
	if ! cc -O3 -ffast-math -fPIC -shared -o /usr/local/lib/libsdr_dsp.so \
			"$MRRC_HOME/sdr_dsp.c" -lm; then
		echo "WARNING: libsdr_dsp.so did not rebuild; the SDR receiver and the" >&2
		echo "         rtlsdr radio backend will report a missing library." >&2
	fi
	if [ "${MRRC_SDR:-on}" != "off" ] && [ -f /usr/local/lib/libsdrplay_api.so.3 ]; then
		if cc -O2 -fPIC -shared -o /usr/local/lib/libsdr_api_shim.so \
				"$MRRC_HOME/sdr_api_shim.c" -I/usr/local/include -lsdrplay_api -lm; then
			ldconfig
		else
			echo "WARNING: libsdr_api_shim.so did not rebuild (vendor API absent?)" >&2
		fi
	fi
fi

# RTL-SDR radio backend access: udev rule + DVB-driver blacklist. Idempotent —
# written only when absent, so an operator's own edit survives the upgrade.
if [ -d /etc/udev/rules.d ] && [ ! -f /etc/udev/rules.d/66-rtlsdr.rules ]; then
	cat >/etc/udev/rules.d/66-rtlsdr.rules <<'RULE'
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2832", MODE:="0666"
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2838", MODE:="0666"
RULE
	chmod 644 /etc/udev/rules.d/66-rtlsdr.rules
	udevadm control --reload 2>/dev/null || true
	udevadm trigger 2>/dev/null || true
fi
if [ -d /etc/modprobe.d ] && [ ! -f /etc/modprobe.d/mrrc-rtlsdr.conf ]; then
	cat >/etc/modprobe.d/mrrc-rtlsdr.conf <<'MODS'
blacklist dvb_usb_rtl28xxu
blacklist rtl2832
blacklist rtl2832_sdr
MODS
	chmod 644 /etc/modprobe.d/mrrc-rtlsdr.conf
fi

# Resolver layout. Boxes built before 2026-10-25 carry the *build container's*
# /etc/resolv.conf inside the image (measured on MRRC-BG1SB: Docker Desktop's
# 192.168.65.7), because the build lends the chroot that file so apt/pip can resolve
# and the base image's stub symlink is never put back. glibc then sends every lookup
# to an address that exists on no customer LAN: 5 s timeout, then failure - while
# `ping <ip>` still works, which is what makes it look like "the network is fine".
# This is the only place the repair reaches an already-shipped box: an update runs as
# root. Idempotent, and a no-op wherever resolv.conf is already the stub symlink.
if [ -f "$MRRC_HOME/linux/fix_resolv_conf.sh" ]; then
	if ! bash "$MRRC_HOME/linux/fix_resolv_conf.sh"; then
		echo "WARNING: /etc/resolv.conf still points at a static file (see above);" >&2
		echo "         name lookups may stall for seconds and then fail." >&2
	fi
fi

# 再来一次：`pip install` 以 root 跑，venv 里会多出 root 属主的文件。
chown -R "$MRRC_USER:$MRRC_USER" "$MRRC_HOME"

# Passport 终端的 443 门需要一个 capability，而 unit 文件是**镜像安装时的产物**，
# 热升级只覆盖 $MRRC_HOME 里的文件，碰不到 /etc。不在这里补，一台盒子即使升到了带
# :443 字节泵的版本，也只会得到 `not started (Permission denied)`，终端刷完一直
# login failed —— 而那正是 2026-11-27 现场的样子。
# 幂等：已经有这一行就什么都不做。
UNIT_FILE=/etc/systemd/system/mrrc-modern.service
if [ -f "$UNIT_FILE" ] && ! grep -q '^AmbientCapabilities=CAP_NET_BIND_SERVICE' "$UNIT_FILE"; then
	sed -i '/^\[Service\]/a AmbientCapabilities=CAP_NET_BIND_SERVICE\nCapabilityBoundingSet=CAP_NET_BIND_SERVICE' "$UNIT_FILE" &&
		systemctl daemon-reload &&
		echo "==> unit: 补上 CAP_NET_BIND_SERVICE（Passport 终端拨的 443）"
fi

# The remote microphone is a new **unit**, not only a new file: a box updating
# from the line before it has no mrrc-remote-mic.service, so try-restart alone
# would leave the daemon uninstalled forever.  Create it only when missing — a
# fresh image (packaging/common/mrrc-service-layer.sh) and a hand-installed box
# keep their own copy, and this never rewrites a unit someone edited.
if [ -f "$MRRC_HOME/remote_mic.py" ] && \
   [ ! -f /etc/systemd/system/mrrc-remote-mic.service ]; then
	cat >/etc/systemd/system/mrrc-remote-mic.service <<UNIT
[Unit]
Description=MRRC remote microphone (Bluetooth voice remote ATVV -> TX PCM)
After=bluetooth.service mrrc-modern.service
Wants=bluetooth.service

[Service]
User=$MRRC_USER
Group=$MRRC_USER
WorkingDirectory=$MRRC_HOME
EnvironmentFile=$MRRC_HOME/env/mrrc.env
ExecStart=$MRRC_HOME/venv/bin/python $MRRC_HOME/remote_mic.py
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal
SyslogIdentifier=mrrc-remotemic

[Install]
WantedBy=multi-user.target
UNIT
	systemctl daemon-reload || true
	systemctl enable mrrc-remote-mic.service 2>/dev/null || true
fi

echo "==> restarting"
systemctl restart mrrc-modern
# The remote daemon is its own process running its own copy of local_ctl.py, so
# restarting the server alone leaves the old key map / volume scaling in memory
# and a fix sits unused in /opt until the box is power-cycled.  try-restart is a
# no-op on a box whose unit was never installed (the pre-2026-10-18 case).
systemctl try-restart mrrc-localctl 2>/dev/null || true
# The root helper is a **long-running process with a frozen verb table**: the new
# `fix-resolv-conf` verb lands on disk with this update and in the process only
# after this line. Without it the page answers `refused: fix-resolv-conf` until
# the box is power-cycled - the same shape as a certificate written to disk and
# never reloaded (2026-10-25, caught while answering "does the DNS repair need
# the newest version?" - it does, and this is half of why).
systemctl try-restart mrrc-box-helper 2>/dev/null || true
# Same "new unit on an existing box" case as localctl above: try-restart is a
# no-op before the unit exists, which is why the install block runs first.
systemctl try-restart mrrc-remote-mic 2>/dev/null || true
systemctl --no-pager --lines=5 status mrrc-modern || true
echo "==> done; env file left untouched at $MRRC_HOME/env/mrrc.env"
