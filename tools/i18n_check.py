#!/usr/bin/env python3
"""List Chinese UI strings in static/ that have no English entry in static/i18n_en.js.

The web UI is translated at runtime by static/i18n.js using the dictionary in
static/i18n_en.js (keys = original Chinese text). After adding or changing Chinese
UI text, run:

    python3 tools/i18n_check.py            # report missing strings per file
    python3 tools/i18n_check.py --json     # machine-readable list

Strings inside console.*() calls and comments are ignored. Exit code 0 always
(this is a report, not a gate).

When you change static/i18n_en.js or static/i18n.js, bump their ``?v=`` in every
page that loads them and the matching entry (and CACHE) in static/sw.js — sw.js is
cache-first, so an unchanged key keeps serving the old dictionary.
"""
import re, sys, json, os
from html.parser import HTMLParser
CJK = re.compile(r'[\u3400-\u9fff\uff00-\uffef\u3000-\u303f]')
HAN = re.compile(r'[\u3400-\u9fff]')
out = {}  # key -> set(files)

def add(s, f):
    s = s.strip()
    if not HAN.search(s): return
    s = re.sub(r'\s+', ' ', s)
    out.setdefault(s, set()).add(f)

def js_strings(src):
    """yield (literal_content, is_console) skipping comments."""
    i, n = 0, len(src)
    res = []
    prev_sig = ''
    while i < n:
        c = src[i]
        if c == '/' and i+1 < n and src[i+1] == '/':
            j = src.find('\n', i); i = n if j < 0 else j; continue
        if c == '/' and i+1 < n and src[i+1] == '*':
            j = src.find('*/', i+2); i = n if j < 0 else j+2; continue
        if c == '/' and prev_sig and prev_sig in '(,=:[!&|?{};+-*%<>~^' :
            # regex literal
            j = i+1; cls=False
            while j < n:
                ch = src[j]
                if ch == '\\': j += 2; continue
                if ch == '[': cls=True
                elif ch == ']': cls=False
                elif ch == '/' and not cls: break
                elif ch == '\n': break
                j += 1
            i = j+1; prev_sig='a'; continue
        if c in '\'"`':
            q = c; j = i+1; buf=[]; parts=[]
            depth=0
            while j < n:
                ch = src[j]
                if ch == '\\' and j+1<n:
                    nx = src[j+1]
                    buf.append({'n':'\n','t':'\t'}.get(nx, nx)); j += 2; continue
                if q == '`' and ch == '$' and j+1<n and src[j+1]=='{':
                    parts.append(''.join(buf)); buf=[]
                    # skip balanced braces, but recurse for nested strings
                    k = j+2; d=1; start=k
                    while k < n and d:
                        if src[k] in '\'"`':
                            # crude skip nested literal
                            qq=src[k]; k+=1
                            while k<n and src[k]!=qq:
                                if src[k]=='\\': k+=1
                                k+=1
                        elif src[k]=='{': d+=1
                        elif src[k]=='}': d-=1
                        k+=1
                    inner = src[start:k-1]
                    for p in js_strings(inner): res.append(p)
                    j = k; continue
                if ch == q: break
                if ch == '\n' and q != '`': break
                buf.append(ch); j += 1
            parts.append(''.join(buf))
            line_start = src.rfind('\n', 0, i)+1
            pre = src[line_start:i]
            is_console = bool(re.search(r'console\.(log|warn|error|info|debug)\(', pre))
            for p in parts: res.append((p, is_console))
            i = j+1; prev_sig='a'; continue
        if not c.isspace(): prev_sig = c if not (c.isalnum() or c in '_$') else 'a'
        i += 1
    return res

VOID = {'area','base','br','col','embed','hr','img','input','link','meta','source','track','wbr'}


class H(HTMLParser):
    def __init__(self, f):
        super().__init__(convert_charrefs=True); self.f=f; self.stack=[]; self.scripts=[]; self.skip_depth=0
    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            if self.skip_depth or any(k == 'data-i18n-skip' for k, _ in attrs):
                return
        else:
            self.stack.append(tag)
            if self.skip_depth or any(k == 'data-i18n-skip' for k, _ in attrs):
                self.skip_depth += 1
                return
        for k,v in attrs:
            if v and k in ('title','placeholder','aria-label','alt','value','content','label','data-tip','data-title','data-confirm','data-help'):
                add(v, self.f)
    def handle_endtag(self, tag):
        if tag in VOID:
            return
        while self.stack:
            t=self.stack.pop()
            if self.skip_depth: self.skip_depth -= 1
            if t==tag: break
    def handle_data(self, d):
        top = self.stack[-1] if self.stack else ''
        if top == 'script': self.scripts.append(d); return
        if self.skip_depth: return
        if top == 'style': return
        add(d, self.f)

def html_fragment(s, f):
    if '<' in s and '>' in s:
        h = H(f); h.feed(s); h.close()
    else:
        add(s, f)

def do_js(src, f, include_console=False):
    for s, cons in js_strings(src):
        if cons and not include_console: continue
        html_fragment(s, f)

def do_html(path, f):
    src = open(path, encoding='utf-8').read()
    # strip html comments
    src = re.sub(r'<!--.*?-->', '', src, flags=re.S)
    h = H(f); h.feed(src); h.close()
    for s in h.scripts: do_js(s, f)



ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_dictionary():
    path = os.path.join(ROOT, "static", "i18n_en.js")
    text = open(path, encoding="utf-8").read()
    start, end = text.index("{"), text.rindex("}")
    return json.loads(text[start:end + 1])


def main(argv):
    import glob
    static = os.path.join(ROOT, "static")
    files = sorted(glob.glob(os.path.join(static, "*.html")) + glob.glob(os.path.join(static, "*.js"))
                   + glob.glob(os.path.join(static, "modules", "*.js"))
                   + glob.glob(os.path.join(static, "ft8", "*.js")))
    files = [f for f in files if not f.endswith(("i18n.js", "i18n_en.js"))]
    for p in files:
        rel = os.path.relpath(p, ROOT)
        if p.endswith(".html"):
            do_html(p, rel)
        else:
            do_js(open(p, encoding="utf-8").read(), rel)
    d = load_dictionary()
    missing = {k: sorted(v) for k, v in out.items() if k not in d}
    if "--json" in argv:
        json.dump(missing, sys.stdout, ensure_ascii=False, indent=1)
        return 0
    by_file = {}
    for k, fs in missing.items():
        for f in fs:
            by_file.setdefault(f, []).append(k)
    total = len(out)
    print(f"{total - len(missing)}/{total} Chinese UI strings have an English entry")
    for f in sorted(by_file):
        print(f"\n{f} ({len(by_file[f])} missing)")
        for k in sorted(by_file[f]):
            print("  " + k)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
