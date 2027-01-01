#!/bin/bash
# MRRC Modern Website — Deploy to www.vlsc.net/mrrc_modern/
set -e

# Configuration — LOCAL_DIR follows this script so the deploy works from any
# machine (the old hardcoded /Users/cheenle path broke on other hosts).
LOCAL_DIR="$(cd "$(dirname "$0")" && pwd)"
REMOTE_HOST="www.vlsc.net"
REMOTE_USER="cheenle"
REMOTE_WEBROOT="/var/www/vlsc.net/mrrc_modern"
BACKUP_DIR="/var/tmp/mrrc_modern_backup_$(date +%Y%m%d_%H%M%S)"

echo "=========================================="
echo "MRRC Modern Website Deployment"
echo "=========================================="
echo ""

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

# One deploy at a time. Two concurrent runs leave two packages in /var/tmp, and
# whichever finishes first deletes them all - which made the other run's prune
# step read an empty manifest and delete sdd/ and images/ from the live site
# (2026-10-02). mkdir is atomic, so it is a lock that works without flock(1).
LOCK_DIR="/tmp/mrrc_modern_deploy.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
	echo -e "${RED}Another deploy is already running ($LOCK_DIR exists).${NC}"
	echo "Refusing to run concurrently - that is what deleted the live sdd/ and images/ trees."
	echo "If you are certain no deploy is running: rmdir $LOCK_DIR"
	exit 1
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null' EXIT

if [ ! -d "$LOCAL_DIR" ]; then
	echo -e "${RED}Error: Local directory not found: $LOCAL_DIR${NC}"
	exit 1
fi

echo "Local directory: $LOCAL_DIR"
echo "Remote host: $REMOTE_HOST"
echo "Remote path: $REMOTE_WEBROOT"
echo ""

cd "$LOCAL_DIR"

echo "Checking required files..."
REQUIRED_FILES=(
	"index.html"
	"zh/index.html"
	"css/scope.css"
	"css/mrrc_modern.scope.css"
	"js/scope.js"
	"images/qr-wechat-group.jpg"
	"sdd.html"
	"answers/index.html"
	"zh/sdd.html"
	"sdd/index.html"
	"sdd/01-executive-summary.html"
	"sdd/15-ptt-safety-architecture.html"
	"images/IMG_8888.PNG"
	"g7250.html"
	"ftx1.html"
	"scu-lan10.html"
	"jz02.html"
	"flex.html"
	"esp32.html"
)
# Note: downloads/*.exe and videos/ are NOT shipped from the repo (gitignored,
# ~45 MB each). They are managed on the server directly; the tar below also
# excludes them so deploys stay small.
#
# images/W103D/ holds the raw source material (phone photos in HEIC/JPG and a
# 4K .MOV) next to the web-sized copies in images/W103D/web/. Only the web/
# copies are referenced by any page, and the raws are ~58 MB of HEIC + video:
# excluding them keeps the package — and the server tree — at what the pages
# actually use. macOS AppleDouble sidecars (`._IMG_*`) come along with the
# originals, hence the second pattern.
for file in "${REQUIRED_FILES[@]}"; do
	if [ ! -f "$file" ]; then
		echo -e "${RED}Error: Required file missing: $file${NC}"
		exit 1
	fi
	echo -e "${GREEN}✓${NC} $file"
done
echo ""

DEPLOY_PACKAGE="/tmp/mrrc_modern_website_$(date +%Y%m%d_%H%M%S).tar.gz"
tar -czf "$DEPLOY_PACKAGE" \
	--exclude='deploy.sh' --exclude='.DS_Store' --exclude='.__*' \
	--exclude='downloads' --exclude='videos' --exclude='__pycache__' \
	--exclude='build_sdd.py' --exclude='build_guide.py' --exclude='build_w103d_guide.py' \
	--exclude='images/W103D/IMG_*' --exclude='images/W103D/._*' \
	-C "$LOCAL_DIR" .
# The published copies of the Windows tools. `downloads/` is excluded from the
# package (it is the server-managed tree), so these travel separately - and they
# used to travel only when a human remembered to `cp` them, which is how a page
# can promise a file the site does not have (2026-10-25: MRRC-FixDNS.cmd).
# tests/test_box_update_cmd.py pins dev_tools/<x>.cmd == website/downloads/<X>.cmd;
# this step is what makes that true after a deploy instead of by hand.
for pair in "mrrc-update.cmd:MRRC-Update.cmd" \
	"mrrc-diag.cmd:MRRC-Diag.cmd" \
	"mrrc-fix-dns.cmd:MRRC-FixDNS.cmd"; do
	src="$LOCAL_DIR/../dev_tools/${pair%%:*}"
	dst="$LOCAL_DIR/downloads/${pair##*:}"
	[ -f "$src" ] || continue
	if ! cmp -s "$src" "$dst"; then
		echo "  syncing $(basename "$dst") from dev_tools/"
		cp "$src" "$dst"
	fi
done

echo -e "${GREEN}✓${NC} Package created: $DEPLOY_PACKAGE"
echo ""

echo "This will:"
echo "  1. Backup current site"
echo "  2. Ensure nginx has a /mrrc_modern/ location"
echo "  3. Upload new files to $REMOTE_WEBROOT"
echo "  4. Set permissions and reload nginx"
echo ""

read -p "Continue with deployment? (y/N): " confirm
if [[ $confirm != [yY] ]]; then
	echo "Deployment cancelled."
	rm "$DEPLOY_PACKAGE"
	exit 0
fi

ssh "$REMOTE_USER@$REMOTE_HOST" <<'EOF'
    set -e
    if [ -d "/var/www/vlsc.net/mrrc_modern" ] && [ "$(ls -A /var/www/vlsc.net/mrrc_modern 2>/dev/null)" ]; then
        sudo mkdir -p /var/tmp
        # Backup WITHOUT downloads/ and videos/ — those are large, server-managed
        # binaries that never change during an HTML deploy. cp -r of the whole
        # site accumulates ~300MB per release and fills the disk (hit 100% in
        # 2026-08-29); rsync with excludes keeps each backup small.
        BK="/var/tmp/mrrc_modern_backup_$(date +%Y%m%d_%H%M%S)"
        sudo rsync -a --exclude='downloads' --exclude='videos' \
            /var/www/vlsc.net/mrrc_modern/ "$BK"/
        # rsync -a copies the source dir's mtime onto "$BK", so `ls -lt` would show
        # the source's timestamp, not the backup's. Touch it so the listing (and
        # anything that sorts by mtime) tells the truth.
        sudo touch "$BK"
        # retention: keep the 3 newest, sorted by NAME (YYYYmmdd_HHMMSS) — never by
        # mtime: on 2026-09-13 all backups shared one mtime inherited from the
        # source dir, so `ls -1dt | tail -n +4` deleted the backup it had just made
        # and the printed rollback path silently pointed at a day-old state.
        ls -1d /var/tmp/mrrc_modern_backup_* 2>/dev/null | sort -r | tail -n +4 \
            | xargs -r -d '\n' sudo rm -rf || true
        echo "Backup created."
    fi
    # Clear any stale/partial deploy packages before the fresh one is scp'd,
    # so the extract glob below always matches exactly one archive (a leftover
    # truncated package once made tar abort with "unexpected end of file").
    sudo rm -f /var/tmp/mrrc_modern_website_*.tar.gz

    # Idempotently add a /mrrc_modern/ location to the nginx site config.
    NGINX_SITE=/etc/nginx/sites-available/vlsc.net
    if [ -f "$NGINX_SITE" ]; then
        sudo python3 - "$NGINX_SITE" << 'PYEOF'
import sys, re
path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    text = f.read()
if "location /mrrc_modern/" in text:
    print("nginx: /mrrc_modern/ location already present")
else:
    block = """    # ── MRRC Modern website (/mrrc_modern/) ──
    location /mrrc_modern/ {
        try_files $uri $uri/ =404;
        autoindex off;
    }
    location = /mrrc_modern {
        return 301 /mrrc_modern/;
    }
"""
    # Insert right before the FT-710 block's closing, keeping /mrrc_ft710/ order.
    marker = "    # ── MRRC FT-710 website (/mrrc_ft710/) ──"
    if marker in text:
        text = text.replace(marker, block + "\n" + marker)
    else:
        text = text.rstrip() + "\n\n" + block
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print("nginx: added /mrrc_modern/ location")
PYEOF
        sudo nginx -t
        sudo systemctl reload nginx
        echo "nginx reloaded."
    else
        echo "WARNING: $NGINX_SITE not found; skipping nginx location setup."
    fi

    sudo mkdir -p /var/www/vlsc.net/mrrc_modern
    sudo chown -R www-data:www-data /var/www/vlsc.net/mrrc_modern
    sudo chmod -R 755 /var/www/vlsc.net/mrrc_modern
EOF

ssh "$REMOTE_USER@$REMOTE_HOST" 'rm -rf /tmp/mrrc-tools && mkdir -p /tmp/mrrc-tools'
# Every Windows-side tool the pages hand out. Missing ones are skipped below, so
# an older checkout still deploys — but a tool *added* to a page and forgotten
# here is a dead download link, which is exactly how MRRC-FixDNS.cmd went a day
# without being published (2026-10-25).
scp -q "$LOCAL_DIR"/downloads/MRRC-Update.cmd "$LOCAL_DIR"/downloads/MRRC-Diag.cmd \
	"$LOCAL_DIR"/downloads/MRRC-FixDNS.cmd "$LOCAL_DIR"/downloads/MRRC-FixDNS.sh \
	"$LOCAL_DIR"/downloads/MRRC-Update-SSH.cmd "$LOCAL_DIR"/downloads/MRRC-W103D-Flash.cmd \
	"$LOCAL_DIR"/downloads/MRRC-W103D-Flash.ps1 \
	"$REMOTE_USER@$REMOTE_HOST:/tmp/mrrc-tools/" 2>/dev/null || true
scp "$DEPLOY_PACKAGE" "$REMOTE_USER@$REMOTE_HOST:/var/tmp/"

ssh "$REMOTE_USER@$REMOTE_HOST" <<'EOF'
    set -e
    sudo tar -xzf "/var/tmp/mrrc_modern_website_"*.tar.gz -C /var/www/vlsc.net/mrrc_modern --overwrite
    # The Windows tools are not in that package (downloads/ is excluded on
    # purpose); they arrive on their own. Missing ones are skipped, so an older
    # checkout still deploys.
    for f in MRRC-Update.cmd MRRC-Diag.cmd MRRC-FixDNS.cmd MRRC-FixDNS.sh \
             MRRC-Update-SSH.cmd MRRC-W103D-Flash.cmd MRRC-W103D-Flash.ps1; do
        if [ -f "/tmp/mrrc-tools/$f" ]; then
            case "$f" in
                *.sh) sudo install -m 755 "/tmp/mrrc-tools/$f" \
                          "/var/www/vlsc.net/mrrc_modern/downloads/$f" ;;
                *)    sudo install -m 644 "/tmp/mrrc-tools/$f" \
                          "/var/www/vlsc.net/mrrc_modern/downloads/$f" ;;
            esac
            echo "downloads/$f updated"
        fi
    done
    rm -rf /tmp/mrrc-tools
    # tar -x never deletes: the SDD/guide builders an earlier package published are
    # still served (measured 2026-09-13: /mrrc_modern/build_sdd.py and build_guide.py
    # both HTTP 200). Build-time tooling must not be in the DocumentRoot at all.
    sudo rm -f /var/www/vlsc.net/mrrc_modern/build_sdd.py /var/www/vlsc.net/mrrc_modern/build_guide.py /var/www/vlsc.net/mrrc_modern/build_w103d_guide.py
    echo "Pruned tooling that older versions of this script published."
    sudo chown -R www-data:www-data /var/www/vlsc.net/mrrc_modern
    sudo chmod -R 755 /var/www/vlsc.net/mrrc_modern
    find /var/www/vlsc.net/mrrc_modern -type f -name "*.html" -exec sudo chmod 644 {} \;
    find /var/www/vlsc.net/mrrc_modern -type f -name "*.css" -exec sudo chmod 644 {} \;
    find /var/www/vlsc.net/mrrc_modern -type f -name "*.js" -exec sudo chmod 644 {} \; 2>/dev/null || true
    find /var/www/vlsc.net/mrrc_modern/downloads -type f -name "*.exe" -exec sudo chmod 644 {} \; 2>/dev/null || true
      # Prune files the repo no longer has. Extraction only overwrites, so a
      # removed page or diagram used to stay published forever (found when three
      # diagrams from a *different* project were deleted from the repo and kept
      # serving).  Scope is limited to the generated trees on purpose:
      # downloads/ and videos/ are server-managed and never touched.
      #
      # Three guards, added after two concurrent runs of this script deleted sdd/
      # and images/ from the live site (2026-10-02). The run that finished first
      # removes every package below, so the second run's `ls -1t` matched nothing,
      # `tar -tzf ""` failed, and because a pipeline's exit status comes from its
      # LAST command (`sort -u`, which succeeds) `set -e` did not stop it. The
      # manifest was therefore empty, `comm -23` reported every file on disk as
      # stale, and the loop deleted the lot. An empty manifest must never be read
      # as "delete everything".
      TARBALL=$(ls -1t /var/tmp/mrrc_modern_website_*.tar.gz 2>/dev/null | head -1)
      if [ -z "$TARBALL" ] || [ ! -f "$TARBALL" ]; then
          echo "PRUNE SKIPPED: no deploy package in /var/tmp - refusing to treat every file as stale."
      else
          tar -tzf "$TARBALL" | sed 's|^\./||' | grep -E '^(sdd|images)/' | sort -u > /var/tmp/_deployed_list.txt
          if [ ! -s /var/tmp/_deployed_list.txt ]; then
              echo "PRUNE SKIPPED: $TARBALL lists no sdd/ or images/ files - refusing to delete the site."
          else
              SHIPPED=$(wc -l < /var/tmp/_deployed_list.txt)
              for dir in sdd images; do
                  if [ -d "/var/www/vlsc.net/mrrc_modern/$dir" ]; then
                      find "/var/www/vlsc.net/mrrc_modern/$dir" -type f \
                          | sed 's|^/var/www/vlsc.net/mrrc_modern/||' | sort > /var/tmp/_on_disk.txt
                      comm -23 /var/tmp/_on_disk.txt /var/tmp/_deployed_list.txt > /var/tmp/_stale_list.txt
                      STALE=$(grep -c . /var/tmp/_stale_list.txt || true)
                      if [ "$STALE" -ge "$SHIPPED" ]; then
                          echo "PRUNE SKIPPED for $dir/: $STALE stale >= $SHIPPED shipped - the manifest is suspect, not the site."
                      else
                          while read -r stale; do
                              [ -n "$stale" ] && sudo rm -f "/var/www/vlsc.net/mrrc_modern/$stale" && echo "pruned $stale"
                          done < /var/tmp/_stale_list.txt
                      fi
                  fi
              done
          fi
      fi
      sudo rm -f /var/tmp/_deployed_list.txt /var/tmp/_on_disk.txt /var/tmp/_stale_list.txt
    rm -f "/var/tmp/mrrc_modern_website_"*.tar.gz
    sudo nginx -t
    sudo systemctl reload nginx
    echo ""
    echo "MRRC Modern deployment complete!"
    echo "URL: https://www.vlsc.net/mrrc_modern/"
EOF

rm -f "$DEPLOY_PACKAGE"

echo ""
# ── Handheld page: its own destination ────────────────────────────────
# The shared navigation (js/global-nav.js) links "Handheld" to the absolute path
# /mrrc_handheld/, not to /mrrc_modern/mrrc_handheld/. That page therefore has a
# second home, and it used to be published by hand: on 2026-11-22 the page was
# updated here, this script shipped it under /mrrc_modern/ where nothing links,
# and the entry the reader actually clicks kept serving the old copy for a day.
echo "→ Publishing mrrc_handheld/ to /mrrc_handheld/ (the path the nav uses)"
rsync -a --rsync-path="sudo rsync" "$LOCAL_DIR/mrrc_handheld/" \
	"$REMOTE_USER@$REMOTE_HOST:/var/www/vlsc.net/mrrc_handheld/"
ssh "$REMOTE_USER@$REMOTE_HOST" \
	'sudo chown -R www-data:www-data /var/www/vlsc.net/mrrc_handheld'
echo -e "${GREEN}✓${NC} /mrrc_handheld/ updated"
echo ""

echo -e "${GREEN}Deployment Complete!${NC}"
echo "https://www.vlsc.net/mrrc_modern/"
echo ""
echo "Rollback: ssh $REMOTE_USER@$REMOTE_HOST"
echo "  # Restore this site only. The DocumentRoot is shared: rm -rf on it would"
echo "  # destroy the portal and every other sub-site. rsync-merge keeps downloads/."
echo "  B=\$(ls -1d /var/tmp/mrrc_modern_backup_* | sort -r | head -1)"
echo "  sudo rsync -a \$B/ $REMOTE_WEBROOT/"
