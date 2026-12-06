/*
 * MRRC Modern — lightweight UI internationalisation (English / 中文).
 *
 * The UI was written in Chinese, with strings hard-coded in HTML and JS. Rather
 * than rewrite every page, this module translates the *rendered* text:
 *
 *   - MRRC_I18N.t(str, vars)  translate a source (Chinese) string or key; {name}
 *                             placeholders are filled from `vars`.
 *   - data-i18n / data-i18n-title / data-i18n-placeholder / data-i18n-aria-label
 *                             attributes: explicit keys for static markup.
 *   - A DOM pass + MutationObserver that translates text nodes and the
 *     title / placeholder / aria-label / alt attributes, including text that JS
 *     inserts later (toasts, status lines, dialogs). alert/confirm/prompt are
 *     wrapped too. Elements inside [data-i18n-skip], [translate="no"] or
 *     .notranslate are left alone.
 *
 * The dictionary (window.MRRC_I18N_EN, from i18n_en.js) maps the original
 * Chinese source text to English. When the active language is Chinese nothing
 * is touched, so Chinese users see exactly the original UI.
 *
 * Language resolution:
 *   1. localStorage "mrrc_lang" ("en" | "zh") — set by the language selector
 *   2. server default MRRC_UI_LANG ("en" | "zh"; "auto" = no preference),
 *      injected by the server as window.MRRC_UI_LANG_DEFAULT when it serves
 *      /i18n.js (or <meta name="mrrc-ui-lang" content="...">)
 *   3. the browser: navigator.languages[0] starting with "zh" → 中文, else English
 */
(function () {
  'use strict';
  if (window.MRRC_I18N) return;

  var STORE_KEY = 'mrrc_lang';
  var HAN = /[\u3400-\u9fff]/;
  var HAN_CHAR = /[\u3400-\u9fff]/;
  var ALNUM = /[A-Za-z0-9]/;

  function norm(v) {
    v = String(v == null ? '' : v).trim().toLowerCase();
    if (v === 'auto') return 'auto';
    if (v.indexOf('zh') === 0) return 'zh';
    if (v.indexOf('en') === 0) return 'en';
    return '';
  }

  function storedPref() {
    try {
      var v = norm(window.localStorage.getItem(STORE_KEY));
      return v === 'en' || v === 'zh' ? v : '';
    } catch (e) {
      return '';
    }
  }

  function serverDefault() {
    var v = window.MRRC_UI_LANG_DEFAULT;
    if (!v) {
      var m = document.querySelector('meta[name="mrrc-ui-lang"]');
      if (m) v = m.getAttribute('content');
    }
    v = norm(v);
    return v === 'en' || v === 'zh' ? v : '';
  }

  function browserLang() {
    var list = [];
    try {
      if (navigator.languages && navigator.languages.length) list = navigator.languages;
      else list = [navigator.language || navigator.userLanguage || ''];
    } catch (e) { /* ignore */ }
    var first = String(list[0] || '').toLowerCase();
    return first.indexOf('zh') === 0 ? 'zh' : 'en';
  }

  var lang = storedPref() || serverDefault() || browserLang();
  var DICT = window.MRRC_I18N_EN || {};
  var active = lang === 'en';

  try {
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  } catch (e) { /* ignore */ }

  // ── string translation ────────────────────────────────────────────────

  var FULLWIDTH = {
    '：': ': ', '，': ', ', '。': '. ', '（': ' (', '）': ') ', '！': '! ',
    '？': '? ', '、': ', ', '；': '; ', '「': '"', '」': '"', '『': '"',
    '』': '"', '“': '"', '”': '"', '‘': "'", '’': "'", '【': '[', '】': ']',
    '　': ' ', '《': '"', '》': '"', '～': '~'
  };

  var index = null; // first char -> [keys, longest first]
  var patterns = []; // printf-style keys ("迹线 %d") compiled to regexes
  function escapeRe(x) {
    return x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }
  function compilePattern(k) {
    var re = '';
    var parts = k.split(/(%(?:\.\d)?[dsf]|%%)/);
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i];
      if (p === '%%') re += '%';
      else if (p === '%d') re += '(-?\\d+)';
      else if (/^%(\.\d)?f$/.test(p)) re += '(-?[\\d.]+)';
      else if (p === '%s') re += '([\\s\\S]+?)';
      else re += escapeRe(p);
    }
    return new RegExp('^' + re + '$');
  }
  function buildIndex() {
    index = Object.create(null);
    var keys = Object.keys(DICT);
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      if (!k) continue;
      if (/%(\.\d)?[dsf]/.test(k)) {
        patterns.push({ re: compilePattern(k), out: DICT[k] });
        continue;
      }
      var c = k.charAt(0);
      (index[c] || (index[c] = [])).push(k);
    }
    for (var c2 in index) index[c2].sort(function (a, b) { return b.length - a.length; });
  }

  function lookup(key) {
    if (Object.prototype.hasOwnProperty.call(DICT, key)) return DICT[key];
    return null;
  }

  function fullwidthToAscii(s) {
    return s.replace(/[：，。（）！？、；「」『』“”‘’【】　《》～]/g, function (ch) {
      return FULLWIDTH[ch] || ch;
    });
  }

  function tidy(s) {
    return s
      .replace(/ {2,}/g, ' ')
      .replace(/ ([,.;:!?)\]])/g, '$1')
      .replace(/([(\[]) /g, '$1');
  }

  // Translate a single line of text (no newlines). Returns the input when
  // nothing could be translated.
  function translateLine(line) {
    if (!HAN.test(line)) return line;
    var m = /^(\s*)([\s\S]*?)(\s*)$/.exec(line);
    var lead = m[1], core = m[2], trail = m[3];
    var key = core.replace(/\s+/g, ' ');
    var hit = lookup(key);
    if (hit != null) return lead + hit + trail;
    // trailing full-width punctuation variant: "保存失败：" vs "保存失败"
    var pm = /^([\s\S]*?)([：:，,。.！!？?；;…]+)$/.exec(key);
    if (pm) {
      hit = lookup(pm[1]);
      if (hit != null) return lead + hit + fullwidthToAscii(pm[2]).replace(/\s+$/, '') + trail;
    }
    if (!index) buildIndex();
    // printf-style messages from the server ("迹线 %d", "正在%s，…")
    for (var p = 0; p < patterns.length; p++) {
      var pm2 = patterns[p].re.exec(key);
      if (!pm2) continue;
      var gi = 1;
      var filled = patterns[p].out.replace(/%(\.\d)?[dsf]|%%/g, function (tok) {
        if (tok === '%%') return '%';
        var g = pm2[gi++];
        return g == null ? '' : translateLine(g);
      });
      return lead + filled + trail;
    }
    // Segment pass: replace every known phrase inside the string (handles text
    // built by concatenation, e.g. "电台电源：" + state).
    var out = '';
    var changed = false;
    var i = 0;
    var n = core.length;
    var prevUnmatchedHan = false; // previous source char was Chinese we could not translate
    while (i < n) {
      var ch = core.charAt(i);
      var matched = prevUnmatchedHan ? null : matchAt(core, i);
      if (matched) {
        // Only take a phrase that ends at a word boundary: followed by
        // non-Chinese text or by another known phrase. Otherwise it is part of
        // an unknown longer word and translating it would produce gibberish.
        var after = core.charAt(i + matched.length);
        if (HAN_CHAR.test(after) && !matchAt(core, i + matched.length)) matched = null;
      }
      if (matched) {
        var tr = DICT[matched];
        var prev = out.charAt(out.length - 1);
        if (prev && ALNUM.test(prev) && /^[A-Za-z0-9(]/.test(tr)) out += ' ';
        out += tr;
        var nxt = core.charAt(i + matched.length);
        if (nxt && ALNUM.test(nxt) && ALNUM.test(tr.charAt(tr.length - 1))) out += ' ';
        i += matched.length;
        changed = true;
        prevUnmatchedHan = false;
      } else {
        out += ch;
        prevUnmatchedHan = HAN_CHAR.test(ch);
        i++;
      }
    }
    if (!changed) return line;
    return lead + tidy(fullwidthToAscii(out)).trim() + trail;
  }

  // Longest known phrase starting at core[i], or null.
  function matchAt(core, i) {
    var ch = core.charAt(i);
    var cands = index[ch];
    if (!cands) return null;
    for (var j = 0; j < cands.length; j++) {
      var k = cands[j];
      if (core.substr(i, k.length) !== k) continue;
      // A one-character phrase only counts when it stands alone (e.g. the
      // "秒" in "12 秒"), never next to other Chinese text.
      var hanCount = (k.match(/[\u3400-\u9fff]/g) || []).length;
      if (hanCount < 2) {
        var before = i > 0 ? core.charAt(i - 1) : '';
        var after = core.charAt(i + k.length);
        if (HAN_CHAR.test(before) || HAN_CHAR.test(after)) continue;
      }
      return k;
    }
    return null;
  }

  function hanCount(x) {
    var c = x.match(/[\u3400-\u9fff]/g);
    return c ? c.length : 0;
  }

  var cache = new Map();
  function translate(s) {
    if (!active || s == null) return s;
    s = String(s);
    if (!HAN.test(s)) return s;
    var c = cache.get(s);
    if (c !== undefined) return c;
    var r;
    if (s.indexOf('\n') >= 0) {
      // HTML source wraps long sentences across lines: try the whole text with
      // whitespace collapsed first, then line by line (alert/confirm messages),
      // and keep whichever leaves less Chinese behind.
      var m = /^(\s*)([\s\S]*?)(\s*)$/.exec(s);
      var whole = lookup(m[2].replace(/\s+/g, ' '));
      if (whole != null) {
        r = m[1] + whole + m[3];
      } else {
        r = s.split('\n').map(translateLine).join('\n');
        if (HAN.test(r)) {
          var flat = translateLine(s.replace(/\s*\n\s*/g, ' '));
          if (hanCount(flat) < hanCount(r)) r = flat;
        }
      }
    } else {
      r = translateLine(s);
    }
    if (cache.size > 5000) cache.clear();
    cache.set(s, r);
    return r;
  }

  function fill(s, vars) {
    if (!vars) return s;
    return String(s).replace(/\{(\w+)\}/g, function (all, name) {
      return Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : all;
    });
  }

  /** Translate `key` (usually the original Chinese text) for the active language. */
  function t(key, vars) {
    var s = key;
    if (active) {
      var hit = lookup(String(key));
      s = hit != null ? hit : translate(String(key));
    }
    return fill(s, vars);
  }

  // ── DOM pass ──────────────────────────────────────────────────────────

  var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, TEXTAREA: 1, NOSCRIPT: 1, TEMPLATE: 1 };
  var ATTRS = ['title', 'placeholder', 'aria-label', 'alt'];
  var SKIP_SEL = '[data-i18n-skip],[translate="no"],.notranslate,[contenteditable="true"]';

  function skipped(el) {
    if (!el || el.nodeType !== 1) return true;
    if (SKIP_TAGS[el.tagName]) return true;
    return !!(el.closest && el.closest(SKIP_SEL));
  }

  // Attributes (placeholder/title/…) are UI even on a <textarea>, whose text is not.
  function attrsSkipped(el) {
    if (!el || el.nodeType !== 1) return true;
    return !!(el.closest && el.closest(SKIP_SEL));
  }

  function translateTextNode(node) {
    var v = node.nodeValue;
    if (!v || !HAN.test(v)) return;
    var parent = node.parentNode;
    if (!parent || skipped(parent)) return;
    var r = translate(v);
    if (r === v) return;
    // Chinese fragments sit flush against neighbouring inline elements; English
    // needs a space there.
    if (node.previousSibling && !/^\s/.test(r) && /^[A-Za-z0-9("“—]/.test(r) && !/^\s/.test(v)) {
      var pt = node.previousSibling.textContent || '';
      if (pt && /[A-Za-z0-9)\]”"%:.,;?!\u3400-\u9fff）」？！]$/.test(pt)) r = ' ' + r;
    }
    if (node.nextSibling && !/\s$/.test(r) && /[A-Za-z0-9).:,;"”]$/.test(r) && !/\s$/.test(v)) {
      var nt = node.nextSibling.textContent || '';
      if (nt && /^[A-Za-z0-9("“<\u3400-\u9fff（「]/.test(nt)) r = r + ' ';
    }
    // A full-width "：，。" carries its own spacing; the ASCII one needs a space
    // before whatever text JS later puts in the next element.
    if (/[：，。；！？]$/.test(v) && /[:,.;!?]$/.test(r)) r += ' ';
    node.nodeValue = r;
  }

  function translateAttrs(el) {
    if (el.hasAttribute('data-i18n')) {
      var key = el.getAttribute('data-i18n');
      if (key) el.textContent = t(key);
    }
    for (var i = 0; i < ATTRS.length; i++) {
      var a = ATTRS[i];
      var explicit = el.getAttribute('data-i18n-' + a);
      if (explicit) {
        el.setAttribute(a, t(explicit));
        continue;
      }
      var v = el.getAttribute(a);
      if (v && HAN.test(v)) {
        var r = translate(v);
        if (r !== v) el.setAttribute(a, r);
      }
    }
    if (el.tagName === 'INPUT') {
      var type = (el.getAttribute('type') || '').toLowerCase();
      if (type === 'button' || type === 'submit' || type === 'reset') {
        var val = el.value;
        if (val && HAN.test(val)) el.value = translate(val);
      }
    }
  }

  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) {
      translateTextNode(root);
      return;
    }
    if (root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
    if (root.nodeType === 1) {
      if (attrsSkipped(root)) return;
      translateAttrs(root);
      if (SKIP_TAGS[root.tagName]) return;
    }
    var tw = document.createTreeWalker(root, 5 /* SHOW_ELEMENT|SHOW_TEXT */, {
      acceptNode: function (n) {
        if (n.nodeType === 1) {
          if (n.matches && n.matches(SKIP_SEL)) return 2;
          if (SKIP_TAGS[n.tagName]) {
            translateAttrs(n); // e.g. a <textarea placeholder>; never its text
            return 2;
          }
        }
        return 1;
      }
    });
    var node;
    while ((node = tw.nextNode())) {
      if (node.nodeType === 3) translateTextNode(node);
      else translateAttrs(node);
    }
  }

  function translateTitle() {
    if (document.title && HAN.test(document.title)) {
      var r = translate(document.title);
      if (r !== document.title) document.title = r;
    }
  }

  var observer = null;
  function startObserver() {
    if (observer || !window.MutationObserver) return;
    observer = new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var r = records[i];
        if (r.type === 'childList') {
          for (var j = 0; j < r.addedNodes.length; j++) walk(r.addedNodes[j]);
        } else if (r.type === 'characterData') {
          translateTextNode(r.target);
        } else if (r.type === 'attributes') {
          var el = r.target;
          if (!attrsSkipped(el)) {
            var v = el.getAttribute(r.attributeName);
            if (v && HAN.test(v)) {
              var tv = translate(v);
              if (tv !== v) el.setAttribute(r.attributeName, tv);
            }
          }
        }
      }
    });
    observer.observe(document.documentElement, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS
    });
  }

  function wrapDialogs() {
    ['alert', 'confirm', 'prompt'].forEach(function (name) {
      var orig = window[name];
      if (typeof orig !== 'function') return;
      window[name] = function (msg) {
        var args = Array.prototype.slice.call(arguments);
        if (args.length) args[0] = translate(msg == null ? msg : String(msg));
        return orig.apply(window, args);
      };
    });
  }

  // ── language selector ────────────────────────────────────────────────

  function preference() {
    return storedPref() || 'auto';
  }

  function setPreference(v, opts) {
    v = norm(v) || 'auto';
    try {
      if (v === 'auto') window.localStorage.removeItem(STORE_KEY);
      else window.localStorage.setItem(STORE_KEY, v);
    } catch (e) { /* private mode: nothing to persist */ }
    if (!opts || opts.reload !== false) window.location.reload();
  }

  function wireSelectors(root) {
    var sels = (root || document).querySelectorAll('select[data-mrrc-lang-select]');
    for (var i = 0; i < sels.length; i++) {
      var s = sels[i];
      if (s.__mrrcLangWired) continue;
      s.__mrrcLangWired = true;
      s.value = preference();
      s.addEventListener('change', function (ev) { setPreference(ev.target.value); });
    }
  }

  window.MRRC_I18N = {
    lang: lang,
    t: t,
    translate: translate,
    translateElement: walk,
    preference: preference,
    setPreference: setPreference,
    serverDefault: serverDefault,
    browserLang: browserLang,
    STORE_KEY: STORE_KEY
  };
  // Short alias for page scripts.
  window.mrrcT = t;

  function onReady() {
    wireSelectors(document);
    if (active) {
      translateTitle();
      walk(document.body);
    }
  }

  if (active) {
    wrapDialogs();
    startObserver();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', onReady);
  else onReady();
})();
