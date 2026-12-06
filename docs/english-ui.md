# English UI / language detection

The web UI was written in Chinese. This fork adds an English UI that is chosen
automatically from the browser language.

## How the language is picked

1. **Your choice in the UI** — ☰ menu → *Language / 语言*, or the first card in
   `/settings`. Stored per browser in `localStorage` (`mrrc_lang`). *Auto* clears it.
2. **Box default** — `MRRC_UI_LANG` in the env file: `auto` (default), `en` or `zh`.
3. **Browser** — first preferred language starting with `zh` → 中文, anything else → English.

So a phone or PC with an English browser gets English with no setup.

## How it works

- `static/i18n.js` resolves the language, sets `<html lang>`, and in English mode
  translates the rendered page: text nodes, `title` / `placeholder` / `aria-label` /
  `alt`, `data-i18n*` attributes, and anything scripts add later (toasts, status
  lines, dialogs) through a `MutationObserver`; `alert` / `confirm` / `prompt` are
  wrapped. `MRRC_I18N.t(key, vars)` is available to scripts.
- `static/i18n_en.js` is the dictionary: original Chinese text → English
  (printf-style keys such as `迹线 %d` cover server-formatted messages).
- The server serves `/i18n.js` with `window.MRRC_UI_LANG_DEFAULT` prepended. Both
  scripts are public so the login, setup and SDR pages can use them.
- In Chinese mode nothing in the page is modified.
- Elements marked `data-i18n-skip`, `translate="no"` or `.notranslate` are left
  alone (used for the language selector and for assistant chat content).

## Maintaining it

- `python3 tools/i18n_check.py` lists Chinese UI strings with no English entry.
- After editing `i18n.js` / `i18n_en.js`, bump `?v=` on the pages and in `sw.js`
  (plus `CACHE`) — the service worker is cache-first.

## Deploying to a Raspberry Pi box (image install in /opt/mrrc_modern)

The branch is upstream `main` (v1.29.15) plus the English UI, so deploy the whole
tree, keeping the box's own state files:

```bash
# on the Pi
cd ~ && git clone --depth 1 -b english-ui https://github.com/plane-crazy/mrrc_modern.git mrrc-en
sudo systemctl stop mrrc-modern
sudo tar -C /opt -czf ~/mrrc_modern-backup-$(date +%F).tgz --exclude=mrrc_modern/venv mrrc_modern
sudo rsync -a --exclude .git --exclude venv --exclude env \
     --exclude mem_channels.json --exclude audio-levels.json --exclude atr1000_tuner.json \
     --exclude auth-tokens.json --exclude recordings \
     ~/mrrc-en/ /opt/mrrc_modern/
sudo chown -R mrrc:mrrc /opt/mrrc_modern
sudo -u mrrc /opt/mrrc_modern/venv/bin/pip install -r /opt/mrrc_modern/requirements.txt
# optional: force English for every browser
echo 'MRRC_UI_LANG=en' | sudo tee -a /opt/mrrc_modern/env/mrrc.env
sudo systemctl start mrrc-modern
```

Reload the page twice on the phone (the first load installs the new service worker).
Note that the box's built-in *Software update* installs upstream releases and will
overwrite these files; re-run the rsync after such an update (or merge upstream into
this branch first).
