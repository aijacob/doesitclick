#!/usr/bin/env python3
"""
doesitclick - load a web page in a real browser and report what is broken.

Usage:
  python3 doesitclick.py index.html                  # a page
  python3 doesitclick.py ./my-site --pages 20        # follow links through a site
  python3 doesitclick.py site/blog/post.html --root site   # a page that uses /absolute paths
  python3 doesitclick.py block.html                  # an HTML fragment (Elementor block)
  python3 doesitclick.py ./app --click               # press every button (local only)
  python3 doesitclick.py ./WebGLBuild --wait-for "Loaded" --timeout 60000
  python3 doesitclick.py https://example.com --viewports mobile,360x640,500x800:desktop

Problems make the check fail. Warnings are printed for a person to judge
(add --strict to fail on them too). Full detail goes to report.json.

Custom sizes whose shorter side is 500px or less are emulated as phones. Add
:mobile, :tablet or :desktop to a size to choose the emulation yourself.

Exit code: 0 no problems
           1 problems found
           2 a page failed to load
           3 the check could not run (bad path or option, no index.html,
             Playwright or its browser missing, a crash in this tool)
"""
import argparse
import base64
import json
import re
import sys
import threading
import time
import traceback
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urldefrag, urlsplit

__version__ = "1.1.0"

VIEWPORTS = {"desktop": (1280, 800), "tablet": (820, 1180), "mobile": (390, 844)}
PHONE_MAX_SHORT_SIDE = 500
SLICE = 4000  # longer pages are saved in slices this tall, so text stays readable when viewed
MAX_SLICES = 12
MAX_CLICKS = 40
EXIT_CANNOT_RUN = 3
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
UNREACHABLE = re.compile(r"ERR_(NAME_NOT_RESOLVED|TUNNEL_CONNECTION_FAILED|PROXY\w*|INTERNET_DISCONNECTED|"
                         r"CONNECTION_\w+|ADDRESS_UNREACHABLE|TIMED_OUT|CERT_\w+)")
NOT_A_PAGE = re.compile(r"\.(pdf|zip|jpe?g|png|gif|webp|avif|svg|ico|mp4|webm|mp3|wav|docx?|xlsx?|pptx?|"
                        r"apk|dmg|exe|xml|json|txt|css|js|woff2?)$", re.I)


def is_local(url):
    host = urlsplit(url).hostname or ""
    return host in LOCAL_HOSTS or host.endswith(".localhost")


def cannot_run(message):
    print(message, file=sys.stderr)
    sys.exit(EXIT_CANNOT_RUN)


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 by default, which here means "failed to load"
        self.print_usage(sys.stderr)
        cannot_run(f"{self.prog}: error: {message}")


# ---------------------------------------------------------------- local server

COMPRESSIBLE = {".js", ".mjs", ".wasm", ".data", ".json", ".css", ".html", ".svg", ".txt", ".unityweb"}
FULL_PAGE = re.compile(r"<!doctype|<html[\s>]|<head[\s>]|<body[\s>]|<title[\s>]", re.I)
WRAPPER = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" '
           'content="width=device-width, initial-scale=1"><title>fragment</title></head><body>\n%s\n</body></html>')


def is_fragment(path):
    """True for a piece of HTML with no page around it, such as an Elementor HTML block."""
    path = Path(path)
    if path.suffix.lower() not in (".html", ".htm") or not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"<!--.*?-->|<(script|style|svg|template)\b.*?</\1\s*>", "", text, flags=re.S | re.I)
    return not FULL_PAGE.search(text)


class Handler(SimpleHTTPRequestHandler):
    """Static server that understands pre-compressed game builds and HTML fragments."""

    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm",
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".data": "application/octet-stream",
        ".unityweb": "application/octet-stream",
    }

    @staticmethod
    def _split_encoding(path):
        p = str(path).split("?")[0]
        for ext, enc in ((".br", "br"), (".gz", "gzip")):
            if p.endswith(ext) and Path(p[: -len(ext)]).suffix.lower() in COMPRESSIBLE:
                return p[: -len(ext)], enc
        return p, None

    def send_response(self, code, message=None):
        self.status = code
        super().send_response(code, message)

    def do_GET(self):
        path = self.translate_path(self.path)
        # Only wrap what the browser opens as a page, not HTML that a script fetches.
        opened = self.headers.get("Sec-Fetch-Dest", "document") in ("document", "iframe", "frame")
        if not opened or not is_fragment(path):
            return super().do_GET()
        body = (WRAPPER % Path(path).read_text(encoding="utf-8", errors="replace")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def guess_type(self, path):
        return super().guess_type(self._split_encoding(path)[0])

    def end_headers(self):
        enc = self._split_encoding(self.path)[1]
        if enc and getattr(self, "status", 0) == 200:
            self.send_header("Content-Encoding", enc)
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # the browser dropping a connection is not worth a traceback


def start_server(root):
    server = Server(("127.0.0.1", 0), partial(Handler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def root_for(page):
    """Folder to serve for a single file. Normally its own folder, but a page that uses
    ../css/style.css needs a parent folder too, so climb as far as its links really go."""
    root = page.parent
    if page.suffix.lower() not in (".html", ".htm"):
        return root
    text = page.read_text(encoding="utf-8", errors="replace")
    for ref in re.findall(r"""(?:src|href|poster|data|action)\s*=\s*["']?((?:\.\./)+[^"'\s>?#]*)|"""
                          r"""(?:url\(|from|import|fetch\()\s*["']?((?:\.\./)+[^"'\s)?#]*)""", text, re.I):
        ref = unquote(ref[0] or ref[1])
        top = page.parent
        for _ in range(ref.count("../")):
            top = top.parent
        if (page.parent / ref).exists() and root.is_relative_to(top):
            root = top
    return root


def resolve_target(target, root=None):
    """Return (url, server_or_None). Local paths are served over http://127.0.0.1."""
    if re.match(r"https?://", target, re.I):
        return target, None
    path = Path(target).expanduser().resolve()
    if not path.exists():
        cannot_run(f"Not found: {path}")
    if path.is_file() and path.suffix.lower() not in (".html", ".htm", ".xhtml"):
        cannot_run(f"Not an HTML page: {path}. For PHP and other server pages, start the server and pass its http://localhost address.")
    if path.is_dir():
        index = next((path / n for n in ("index.html", "index.htm") if (path / n).is_file()), None)
        if not index:
            cannot_run(f"No index.html in {path}. Point at the page itself or at the site's root folder.")
        folder = Path(root).expanduser().resolve() if root else path
    else:
        folder = Path(root).expanduser().resolve() if root else root_for(path)
    if not folder.is_dir() or not path.is_relative_to(folder):
        cannot_run(f"{path} is not inside the --root folder {folder}")
    server = start_server(folder)
    inside = path.relative_to(folder).as_posix()
    inside = "" if inside == "." else quote(inside) + ("/" if path.is_dir() else "")
    return f"http://127.0.0.1:{server.server_port}/{inside}", server


def parse_viewport(text):
    """'mobile', '390x844' or '390x844:desktop' -> (name, (width, height), kind)."""
    text = text.strip().lower()
    if text in VIEWPORTS:
        return text, VIEWPORTS[text], text
    size, _, kind = text.partition(":")
    try:
        w, h = (int(n) for n in size.split("x"))
    except ValueError:
        w = h = 0
    if w <= 0 or h <= 0 or (kind and kind not in VIEWPORTS):
        cannot_run(f"Unknown viewport: {text!r}. Use {', '.join(VIEWPORTS)}, WIDTHxHEIGHT "
                   "or WIDTHxHEIGHT:mobile|tablet|desktop")
    kind = kind or ("mobile" if min(w, h) <= PHONE_MAX_SHORT_SIDE else "desktop")
    return f"{w}x{h}-{kind}", (w, h), kind


# ------------------------------------------------------------- in-page scripts

# Lazy images only load near the screen, so walk down the page first. That also
# triggers scroll-based loaders and reveal animations before the screenshot.
# The step limit stops endless feeds. Remaining lazy images (in carousels or
# inner scroll areas) are then switched to eager so they load as well.
LOAD_LAZY_JS = """
async () => {
  const pause = ms => new Promise(r => setTimeout(r, ms));
  const go = y => window.scrollTo({ top: y, behavior: 'instant' });
  const step = Math.max(200, Math.floor(innerHeight * 0.8));
  const bottom = () => document.documentElement.scrollHeight - innerHeight;
  let y = 0, steps = 0;
  while (y < bottom() && steps++ < 100) { y += step; go(y); await pause(60); }
  const reached = y >= bottom();
  const roots = [document];
  for (let i = 0; i < roots.length; i++)
    for (const el of roots[i].querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);
  const imgs = roots.flatMap(r => [...r.querySelectorAll('img')]);
  imgs.forEach(i => { if (i.loading === 'lazy') i.loading = 'eager'; });
  const deadline = Date.now() + 8000;
  while (Date.now() < deadline && imgs.some(i => !i.complete)) await pause(100);
  go(0);
  await pause(200);
  return reached;
}
"""

PAGE_CHECKS_JS = r"""
(touch) => {
  const doc = document.documentElement, body = document.body || doc, vw = doc.clientWidth;
  // querySelectorAll stops at web components, so look inside open shadow roots as well.
  const roots = [document];
  for (let i = 0; i < roots.length; i++)
    for (const el of roots[i].querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);
  const all = sel => roots.flatMap(r => [...r.querySelectorAll(sel)]);
  const up = el => el.assignedSlot || el.parentElement || el.getRootNode().host || null;
  const ignored = el => { for (let p = el; p; p = up(p)) if (p.getAttribute('aria-hidden') === 'true' || p.inert) return true; return false; };
  const cap = (list, n = 10) => [...new Set(list)].slice(0, n);
  const label = el => {
    const id = el.id ? '#' + el.id : '';
    const cls = !id && typeof el.className === 'string' && el.className.trim()
      ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '';
    const text = (el.innerText || el.value || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    return el.tagName.toLowerCase() + id + cls + (text ? ' "' + text + '"' : '');
  };
  const visible = el => el.checkVisibility
    ? el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && el.getClientRects().length > 0
    : el.getClientRects().length > 0;
  const clips = v => v === 'hidden' || v === 'clip' || v === 'auto' || v === 'scroll';
  const insideClip = el => {
    if (getComputedStyle(el).position === 'fixed') return true;  // never makes a page scroll
    for (let p = up(el); p && p !== body && p !== doc; p = up(p)) {
      const s = getComputedStyle(p);
      if (clips(s.overflowX) || s.position === 'fixed') return true;
    }
    return false;
  };

  // Sideways overflow. If html/body clips it, nobody can scroll: content is cut off instead.
  const wide = doc.scrollWidth > vw + 1;
  const hidden = v => v === 'hidden' || v === 'clip';
  const pageClips = hidden(getComputedStyle(doc).overflowX) || hidden(getComputedStyle(body).overflowX);
  const offenders = [], guilty = [];
  if (wide) {
    const rtl = getComputedStyle(doc).direction === 'rtl' || getComputedStyle(body).direction === 'rtl';
    for (const el of all('*')) {
      if (!body.contains(el) && el.getRootNode() === document) continue;
      const r = el.getBoundingClientRect();
      if (!r.width || insideClip(el) || guilty.some(g => g.contains(el))) continue;
      const left = r.left + scrollX, right = r.right + scrollX;  // phones may open scrolled sideways
      if (rtl ? left >= -1 : right <= vw + 1) continue;
      // With clipping on, something parked wholly off screen is a closed menu, not cut off content.
      if (pageClips && (rtl ? right <= 0 : left >= vw)) continue;
      guilty.push(el);
      offenders.push(label(el) + (rtl ? ' (left edge ' + Math.round(left) : ' (right edge ' + Math.round(right)) + 'px)');
      if (offenders.length >= 5) break;
    }
  }

  const imgs = all('img'), src = i => i.currentSrc || i.src || '(img with no src)';

  // Names a screen reader would announce.
  const byIds = ids => (ids || '').split(/\s+/).map(i => document.getElementById(i)?.textContent || '').join(' ').trim();
  const named = el => (el.getAttribute('aria-label') || '').trim() || byIds(el.getAttribute('aria-labelledby')) || (el.title || '').trim();
  const fields = all('input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=reset]):not([type=image]),select,textarea').filter(visible);
  const controls = all('button,[role=button],a[href],input[type=submit],input[type=button],input[type=image]').filter(visible);
  const unnamed = controls.filter(el => !ignored(el) && !named(el) && !(el.alt || '').trim() && !(el.textContent || '').trim() && !(el.value || '').trim()
    && !(el.tagName === 'INPUT' && el.type === 'submit') && ![...el.querySelectorAll('img[alt],svg title,[aria-label]')]
      .some(c => (c.getAttribute('alt') || c.getAttribute('aria-label') || c.textContent || '').trim()));

  // Controls with something on top. Centre each one first so sticky headers don't count.
  const covered = [], small = [];
  const x0 = scrollX, y0 = scrollY;
  for (const el of [...controls, ...fields].slice(0, 200)) {
    if (el.matches(':disabled') || ignored(el) || getComputedStyle(el).pointerEvents === 'none') continue;
    el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    const r = el.getBoundingClientRect();
    if (touch && r.width > 2 && r.height > 2 && (r.width < 24 || r.height < 24) && getComputedStyle(el).display !== 'inline'
        && !el.labels?.length) small.push(label(el) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (r.width < 2 || r.height < 2 || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
    if (getComputedStyle(el).display === 'inline' && el.getClientRects().length > 1) continue;  // wrapped link
    let cut = false;  // clipped by a slider or scroll area rather than covered
    for (let p = up(el); p && p !== body && p !== doc; p = up(p)) {
      if (getComputedStyle(p).overflow === 'visible') continue;
      const b = p.getBoundingClientRect();
      if (x < b.left || x > b.right || y < b.top || y > b.bottom) { cut = true; break; }
    }
    if (cut) continue;
    let hit = document.elementFromPoint(x, y);
    while (hit?.shadowRoot) {
      const inner = hit.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    let related = false;
    for (let p = hit; p; p = up(p)) if (p === el) related = true;
    for (let p = el; p; p = up(p)) if (p === hit) related = true;
    if (!hit || related || [...(el.labels || [])].some(l => l.contains(hit))) continue;
    covered.push(label(el) + ' is under ' + label(hit));
  }
  window.scrollTo({ left: x0, top: y0, behavior: 'instant' });

  const twice = roots.flatMap(r => {
    const ids = [...r.querySelectorAll('[id]')].map(e => e.id).filter(Boolean);
    return ids.filter((x, i) => ids.indexOf(x) !== i);
  });
  const hashes = all('a[href^="#"]').map(a => a.getAttribute('href').slice(1))
    .filter(h => h && h !== '0' && h.toLowerCase() !== 'top' && /^[^/!?=&]+$/.test(h));
  const exists = h => { let d = h; try { d = decodeURIComponent(h); } catch {}
    return roots.some(r => r.getElementById(d) || r.getElementById(h)) || document.getElementsByName(d).length; };
  const drawn = all('img,svg,canvas,video,iframe,input,button,object,embed').some(visible);
  const words = roots.some(r => r === document ? (body.innerText ?? doc.textContent ?? '').trim()
    : [...r.children].some(c => (c.innerText || '').trim()));
  const html = doc.tagName === 'HTML';
  return {
    title: document.title,
    has_viewport_meta: !html || !!document.querySelector('meta[name="viewport"]'),
    page_width: doc.scrollWidth, screen_width: vw,
    horizontal_overflow: wide && !pageClips, clipped_overflow: wide && pageClips,
    overflowing_elements: offenders,
    no_content: html && !words && !drawn,
    canvas_on_first_screen: all('canvas').some(c => { const r = c.getBoundingClientRect();
      return visible(c) && r.width * r.height > innerWidth * innerHeight / 4 && r.top < innerHeight && r.bottom > 0; }),
    broken_images: cap(imgs.filter(i => i.complete && !i.naturalWidth && (i.currentSrc || i.src)).map(src), 50),
    images_still_loading: cap(imgs.filter(i => !i.complete && i.loading !== 'lazy').map(src)),
    images_missing_alt: cap(imgs.filter(i => !i.hasAttribute('alt') && !ignored(i) && !/^(none|presentation)$/.test(i.getAttribute('role')) && !named(i)).map(src)),
    fields_without_label: cap(fields.filter(f => !ignored(f) && !f.labels?.length && !named(f)).map(f => label(f) + (f.name ? ' name=' + f.name : ''))),
    controls_without_name: cap(unnamed.map(label)),
    covered_controls: cap(covered),
    small_tap_targets: cap(small),
    missing_anchors: cap(hashes.filter(h => !exists(h)).map(h => '#' + h)),
    duplicate_ids: cap(twice),
    links: all('a[href]').map(a => a.href).filter(h => typeof h === 'string'),
  };
}
"""

# Same-origin links only, so fetch() is allowed to read the status.
CHECK_LINKS_JS = """
async (urls) => {
  const bad = [];
  const one = async u => {
    try {
      const get = m => fetch(u, { method: m, signal: AbortSignal.timeout(15000) });
      let r = await get('HEAD');
      if (r.status >= 400) r = await get('GET');
      if (r.status === 404 || r.status === 410 || r.status >= 500) bad.push(r.status + ' ' + u);
    } catch (e) { /* redirected off-site or timed out: not proof of a broken link */ }
  };
  for (let i = 0; i < urls.length; i += 6) await Promise.all(urls.slice(i, i + 6).map(one));
  return bad;
}
"""

ONE_COLOUR_JS = """
async (b64) => {
  const bmp = await createImageBitmap(await (await fetch('data:image/png;base64,' + b64)).blob());
  const c = new OffscreenCanvas(bmp.width, bmp.height).getContext('2d');
  c.drawImage(bmp, 0, 0);
  const d = c.getImageData(0, 0, bmp.width, bmp.height).data;
  let other = 0;
  for (let i = 4; i < d.length; i += 4)
    if (Math.abs(d[i] - d[0]) + Math.abs(d[i + 1] - d[1]) + Math.abs(d[i + 2] - d[2]) > 12) other++;
  return other < 20;
}
"""

# Rendering noise can shift a pixel by a shade, so identical bytes is too strict.
SAME_IMAGE_JS = """
async ([a, b]) => {
  const px = async s => {
    const bmp = await createImageBitmap(await (await fetch('data:image/png;base64,' + s)).blob());
    const c = new OffscreenCanvas(bmp.width, bmp.height).getContext('2d');
    c.drawImage(bmp, 0, 0);
    return c.getImageData(0, 0, bmp.width, bmp.height).data;
  };
  const [p, q] = [await px(a), await px(b)];
  if (p.length !== q.length) return false;
  let diff = 0;
  for (let i = 0; i < p.length; i += 4)
    if (Math.abs(p[i] - q[i]) + Math.abs(p[i + 1] - q[i + 1]) + Math.abs(p[i + 2] - q[i + 2]) > 12) diff++;
  return diff < 6;
}
"""

CLICKABLE = ("button:enabled, [role=button]:not([aria-disabled=true]), [role=tab], [role=switch], [role=menuitem], "
             "input[type=button]:enabled, input[type=submit]:enabled, input[type=reset]:enabled, input[type=image]:enabled, "
             "summary, a[href^='#'], a[href^='javascript:'], a:not([href])[onclick]")
# Some buttons do their job without changing a pixel. Note those jobs so they don't look dead.
EFFECTS_JS = """
(() => {
  const did = window.__dicDid = [];
  const wrap = (o, k, text, skip) => {
    if (!o || typeof o[k] !== 'function') return;
    const real = o[k];
    try { o[k] = function (...a) { did.push(text); return skip ? undefined : real.apply(this, a); }; } catch {}
  };
  wrap(window, 'print', 'opened the print dialog', true);
  wrap(window.Clipboard?.prototype, 'writeText', 'copied to the clipboard');
  wrap(window.Clipboard?.prototype, 'write', 'copied to the clipboard');
  wrap(Document.prototype, 'execCommand', 'ran an edit command such as copy');
  wrap(window.Navigator?.prototype, 'share', 'opened the share sheet');
  wrap(window.HTMLMediaElement?.prototype, 'play', 'played media');
  wrap(window.HTMLMediaElement?.prototype, 'pause', 'paused media');
  wrap(window.AudioScheduledSourceNode?.prototype, 'start', 'played a sound');
  wrap(window.SpeechSynthesis?.prototype, 'speak', 'spoke');
  wrap(window.Storage?.prototype, 'setItem', 'saved something in the browser');
  wrap(window.Storage?.prototype, 'removeItem', 'cleared something in the browser');
  document.addEventListener('invalid', () => did.push('asked for missing form fields'), true);
})()
"""
WATCH_JS = """
() => {
  const still = new CSSStyleSheet();  // a blinking text cursor is not the page moving
  still.replaceSync('* { caret-color: transparent !important }');
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, still];
  document.activeElement?.blur?.();  // any press takes focus from an autofocused field
  window.__dic = 0; new MutationObserver(l => { window.__dic += l.length; })
  .observe(document, { subtree: true, childList: true, attributes: true, characterData: true }); }
"""


# --------------------------------------------------------------------- checks

class Checker:
    def __init__(self, playwright, browser, args, out_dir, local):
        self.p, self.browser, self.args, self.out, self.local = playwright, browser, args, out_dir, local
        self.ignore = [re.compile(i) for i in args.ignore]
        self.helper = None
        self.origin = None  # (scheme, host) of the first page once redirects have settled
        self.names = {}  # screenshot prefix -> page, so two pages never share one

    def context(self, size, kind, **extra):
        touch = kind in ("mobile", "tablet")
        opts = dict(viewport={"width": size[0], "height": size[1]}, has_touch=touch,
                    color_scheme="dark" if self.args.dark else "light", **extra)
        if touch and self.args.browser != "firefox":  # Firefox raises on is_mobile
            opts["is_mobile"] = True
            apple = self.args.browser == "webkit"
            device = {"mobile": "iPhone 13" if apple else "Pixel 7",
                      "tablet": "iPad Pro 11" if apple else "Galaxy Tab S9"}[kind]
            if device in self.p.devices:
                opts["user_agent"] = self.p.devices[device]["user_agent"]
        return self.browser.new_context(**opts)

    def in_helper(self, script, *pngs):
        if not self.helper:
            self.helper = self.browser.new_page()
        images = [base64.b64encode(png).decode() for png in pngs]
        return self.helper.evaluate(script, images if len(images) > 1 else images[0])

    def one_colour(self, png):
        try:
            return self.in_helper(ONE_COLOUR_JS, png)
        except Exception:  # noqa: BLE001 - only a hint, never worth failing over
            return False

    def same_image(self, a, b):
        return a == b or self.in_helper(SAME_IMAGE_JS, a, b)

    def open(self, page, url):
        """Load a page. False means it is usable but something on it never finished loading."""
        start = time.monotonic()
        page.goto(url, wait_until="domcontentloaded", timeout=self.args.timeout)
        left = self.args.timeout - (time.monotonic() - start) * 1000
        try:
            page.wait_for_load_state("load", timeout=max(1000, left))
            return True
        except Exception as e:  # noqa: BLE001
            if "Timeout" not in type(e).__name__:
                raise
            return False

    def prefix(self, url, root):
        base = slug = slug_for(url, root)
        n = 2
        while self.names.setdefault(slug.lower(), url) != url:  # some disks ignore case
            slug, n = f"{base}{n}-", n + 1
        return slug

    def wait_ready(self, page, log):
        if self.args.wait_for:
            deadline = time.monotonic() + self.args.timeout / 1000
            while time.monotonic() < deadline:
                if any(self.args.wait_for in line for line in log):
                    break
                try:
                    if page.evaluate("t => (document.body?.innerText || '').includes(t)", self.args.wait_for):
                        break
                except Exception:  # noqa: BLE001 - the page is navigating; look again
                    pass
                page.wait_for_timeout(200)
            else:
                return False
        if self.args.wait:
            page.wait_for_timeout(self.args.wait)
        return True

    def check(self, url, viewport, slug, check_links):
        name, size, kind = viewport
        problems, warnings, log = [], [], []
        r = {"url": url, "viewport": f"{kind} {size[0]}x{size[1]}", "problems": problems, "warnings": warnings}
        unreachable = set()
        host = urlsplit(url).hostname
        listening = [True]

        def add(where, text):
            if listening[0] and text not in where and not any(i.search(text) for i in self.ignore):
                where.append(text)

        blocked_scripts = []

        def on_console(m):
            if not listening[0]:
                return
            if "GPU stall due to ReadPixels" in m.text:
                return  # caused by taking the screenshot, not by the page
            log.append(f"[{m.type}] {m.text}")
            src = (m.location or {}).get("url", "")
            line = (m.location or {}).get("lineNumber", 0)
            if m.type in ("error", "warning") and not m.text.startswith("Failed to load resource"):
                # failed resources are reported once, from the network events below
                add(problems if m.type == "error" else warnings,
                    f"console {m.type}: {m.text[:500]}" + (f" ({src}:{line + 1})" if src else ""))

        def on_failed(req):
            why = req.failure or "failed"
            if "ERR_ABORTED" in why or "NS_BINDING_ABORTED" in why:
                return  # the page cancelled it itself, e.g. a paused video
            if urlsplit(req.url).hostname != host and not is_local(req.url) and UNREACHABLE.search(why):
                unreachable.add(req.url)
                if req.resource_type == "script":
                    blocked_scripts.append(req.url)
                add(warnings, f"could not reach from here (may be this machine's network, not the page): {req.url} {why}")
            else:
                add(problems, f"request failed: {req.url} {why}")

        context = self.context(size, kind)
        try:
            page = context.new_page()
            page.on("console", on_console)
            page.on("pageerror", lambda e: add(problems, f"script error: {str(e)[:500]}"))
            page.on("requestfailed", on_failed)
            page.on("response", lambda s: s.status >= 400 and add(problems, f"HTTP {s.status}: {s.url[:500]}"))
            try:
                finished = self.open(page, url)
            except Exception as e:  # noqa: BLE001
                r["load_error"] = str(e).splitlines()[0]
                if self.origin and "Download is starting" in str(e):
                    r["skipped"] = "a download, not a page"
                return r, []
            if not finished:
                add(warnings, f"still loading after {self.args.timeout} ms: checked as it was")
            here = tuple(urlsplit(page.url)[:2])
            self.origin = self.origin or here
            if here != self.origin:
                r["skipped"] = f"redirects to another site, {here[1]}"
                return r, []

            if not self.wait_ready(page, log):
                add(problems, f"never saw {self.args.wait_for!r} within {self.args.timeout} ms")
            if not self.args.no_scroll and page.evaluate(LOAD_LAZY_JS) is False:
                add(warnings, "page is very long or endless: images past the first 100 screens were not checked")
            shot = self.out / f"{slug}{name}{'-dark' if self.args.dark else ''}.png"
            first = page.screenshot()
            tall = page.evaluate("document.documentElement.scrollHeight")
            r["screenshots"] = shots = [str(shot)]
            if self.args.no_full_page:
                shot.write_bytes(first)
            elif tall <= SLICE * 1.25:
                page.screenshot(path=str(shot), full_page=True)
            else:
                width = page.evaluate("document.documentElement.clientWidth")
                shots.clear()
                for n, top in enumerate(range(0, min(tall, SLICE * MAX_SLICES), SLICE), 1):
                    part = shot.with_name(f"{shot.stem}-{n}.png")
                    page.screenshot(path=str(part), full_page=True,
                                    clip={"x": 0, "y": top, "width": width, "height": min(SLICE, tall - top)})
                    shots.append(str(part))
                if tall > SLICE * MAX_SLICES:
                    add(warnings, f"page is {tall}px tall: screenshots stop at {SLICE * MAX_SLICES}px")

            # The checks scroll carousels and panels about, so they run after the screenshots.
            facts = page.evaluate(PAGE_CHECKS_JS, kind != "desktop")
            links = [u for u in dict.fromkeys(urldefrag(u)[0] for u in facts.pop("links"))
                     if tuple(urlsplit(u)[:2]) == here]
            r["facts"] = {k: [str(x)[:500] for x in v] if isinstance(v, list) else v for k, v in facts.items()}

            self.judge(facts, unreachable, kind, first, lambda t: add(problems, t), lambda t: add(warnings, t))
            if blocked_scripts and any(x.startswith("script error") for x in problems):
                add(warnings, "a script could not be reached from here, which may be what caused the script errors")

            listening[0] = False  # link checks log their own 404s in the console
            if check_links and links:
                bad = page.evaluate(CHECK_LINKS_JS, links[:200])
                listening[0] = True
                for b in bad:
                    add(problems, f"broken link: {b}")
                if len(links) > 200:
                    add(warnings, f"only the first 200 of {len(links)} links were checked")
            r["console_log"] = log[-100:]
            return r, links
        except Exception as e:  # noqa: BLE001 - e.g. the page navigated away or crashed mid-check
            listening[0] = True
            add(problems, f"check stopped early: {str(e).splitlines()[0]}")
            return r, []
        finally:
            context.close()

    def judge(self, f, unreachable, kind, first, problem, warn):
        if self.one_colour(first):
            if f["no_content"]:
                problem("page is blank: no text, images or controls")
            else:
                (problem if f["canvas_on_first_screen"] else warn)(
                    "first screen is one flat colour" + (" (canvas not drawing, or still loading: try --wait-for)"
                                                          if f["canvas_on_first_screen"] else ""))
        who = "; ".join(f["overflowing_elements"]) or "element not identified"
        if f["horizontal_overflow"]:
            problem(f"scrolls sideways: page is {f['page_width']}px on a {f['screen_width']}px screen: {who}")
        elif f["clipped_overflow"] and f["overflowing_elements"]:
            warn(f"content is cut off at the screen edge (overflow hidden): {who}")
        for i in f["broken_images"]:
            if i not in unreachable:
                problem(f"broken image: {i[:200]}")
        if kind != "desktop" and not f["has_viewport_meta"]:
            problem('no <meta name="viewport" content="width=device-width, initial-scale=1">: '
                    "phones show a zoomed-out desktop page")
        for key, text in (("covered_controls", "covered, may not be clickable"),
                          ("images_still_loading", "image had not finished loading"),
                          ("images_missing_alt", "image has no alt text"),
                          ("fields_without_label", "form field has no label"),
                          ("controls_without_name", "button or link has no readable name"),
                          ("small_tap_targets", "tap target under 24px"),
                          ("missing_anchors", "link goes to a section that does not exist"),
                          ("duplicate_ids", "id used more than once")):
            if f[key]:
                warn(f"{text}: " + "; ".join(x[:200] for x in f[key]))

    def click_all(self, url, viewport):
        """Press each button on a freshly loaded page and record what happened."""
        _, size, kind = viewport
        results, total, i = [], None, 0
        while total is None or i < min(total, MAX_CLICKS):
            context = self.context(size, kind, service_workers="block")
            errors, effects, armed, log, before_click = [], [], [False], [], set()
            try:
                def guard(route):
                    q = route.request
                    if q.method not in ("GET", "HEAD", "OPTIONS") and not is_local(q.url):
                        if armed[0]:
                            effects.append(f"tried to send data to {urlsplit(q.url).hostname} (blocked)")
                        return route.abort()
                    return route.continue_()

                context.route("**/*", guard)
                context.add_init_script(EFFECTS_JS)
                page = context.new_page()

                def on_console(m):
                    log.append(m.text)
                    if armed[0] and m.type == "error" and not m.text.startswith("Failed to load resource"):
                        errors.append(m.text)

                def did(text):
                    if armed[0]:  # what the page did by itself while loading doesn't count
                        effects.append(text)

                def on_dialog(d):
                    did(f"{d.type} dialog")
                    d.dismiss()

                def on_request(q):
                    key = (q.method, q.url.split("?")[0])
                    if not armed[0]:
                        before_click.add(key)
                    elif key not in before_click:  # not just the page polling
                        effects.append("network request")

                page.on("pageerror", lambda e: armed[0] and errors.append(str(e)))
                page.on("console", on_console)
                page.on("dialog", on_dialog)
                page.on("popup", lambda _: did("opened a new tab"))
                page.on("download", lambda _: did("download"))
                page.on("filechooser", lambda _: did("opened the file picker"))
                page.on("request", on_request)
                self.open(page, url)
                self.wait_ready(page, log)
                found = page.locator(f"css={CLICKABLE}").locator("visible=true")
                total = found.count() if total is None else total
                if i >= found.count():
                    break
                el = found.nth(i)
                text = el.evaluate("e => (e.innerText || e.value || e.getAttribute('aria-label') || e.id || e.tagName)"
                                   ".trim().replace(/\\s+/g, ' ').slice(0, 50)")
                item = {"control": text}
                results.append(item)
                by_hand = False
                try:
                    el.hover(timeout=3000)
                except Exception as e:  # noqa: BLE001
                    box = el.bounding_box()
                    if "intercepts pointer events" in str(e) or "outside of the viewport" in str(e) or not box:
                        item["result"] = "blocked: could not be reached with a pointer (covered or off screen)"
                        continue
                    # Playwright waits for a control to hold still, which a pulsing one never does.
                    by_hand = True
                    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.evaluate(WATCH_JS)
                page.wait_for_timeout(400)
                def look():  # by default Playwright hides the cursor by editing each field, which looks like a change
                    return page.screenshot(caret="initial")

                a = look()
                page.wait_for_timeout(250)
                b = look()
                moving = not self.same_image(a, b) or page.evaluate("window.__dic") > 0
                before = (page.url.rstrip("#"), page.evaluate("scrollY"))
                quiet = page.evaluate("(window.__dicDid || []).length")
                page.evaluate("window.__dic = 0")
                armed[0] = True
                if by_hand:
                    box = el.bounding_box()
                    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                else:
                    el.click(timeout=3000, no_wait_after=True)
                page.wait_for_timeout(600)
                if page.url.rstrip("#") != before[0]:  # a bare "#" is a link that goes nowhere
                    effects.append("changed the address")
                else:
                    effects += page.evaluate("n => (window.__dicDid || []).slice(n)", quiet)
                if page.url.rstrip("#") == before[0] and page.evaluate("scrollY") != before[1]:
                    effects.append("scrolled")
                if not moving and (page.evaluate("window.__dic || 0") > 0 or not self.same_image(look(), b)):
                    effects.append("changed the page")
                errors = [e for e in errors if not any(x.search(e) for x in self.ignore)]
                item["result"] = (f"error: {'; '.join(dict.fromkeys(errors))}" if errors
                                  else "ok: " + ", ".join(dict.fromkeys(effects)) if effects
                                  else "unclear: the page was already moving, so check by hand" if moving
                                  else "dead: nothing visible happened")
            except Exception as e:  # noqa: BLE001
                if results and "result" not in results[-1]:
                    results[-1]["result"] = ("ok: " + ", ".join(dict.fromkeys(effects)) if effects
                                             else f"unclear: {str(e).splitlines()[0]}")
                elif total is None:
                    return [{"control": "(page)", "result": f"error: could not test the buttons: {str(e).splitlines()[0]}"}], 0
            finally:
                context.close()
                i += 1
        return results, max(0, (total or 0) - MAX_CLICKS)


# ------------------------------------------------------------------------ main

def slug_for(url, root):
    path = urlsplit(url).path
    if url == root:
        return ""
    query = urlsplit(url).query
    return (re.sub(r"[^\w-]+", "-", f"{path} {query}").strip("-")[:60] or "home") + "-"


def main():
    ap = ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="HTML file, folder with index.html, or http(s) URL")
    ap.add_argument("--root", metavar="FOLDER", help="for a local file: the site folder it belongs to, so /css/style.css and similar paths work")
    ap.add_argument("--viewports", default="desktop,mobile",
                    help=f"comma list from {', '.join(VIEWPORTS)} or WIDTHxHEIGHT[:mobile|tablet|desktop] (default: desktop,mobile)")
    ap.add_argument("--pages", type=int, default=1, help="follow same-site links and check up to this many pages")
    ap.add_argument("--links", action="store_true", help="check every same-site link for 404s (always on for local files)")
    ap.add_argument("--click", action="store_true", help="press every button on the first page and report errors and dead ones; local targets only")
    ap.add_argument("--out", default="doesitclick-out", help="folder for screenshots and report.json")
    ap.add_argument("--wait-for", metavar="TEXT", help="wait until TEXT is on the page or in the console")
    ap.add_argument("--wait", type=int, default=1000, help="extra ms to wait after load (default 1000)")
    ap.add_argument("--timeout", type=int, default=30000, help="page load and --wait-for timeout in ms")
    ap.add_argument("--ignore", action="append", default=[], metavar="REGEX", help="leave out findings matching this (repeatable)")
    ap.add_argument("--strict", action="store_true", help="warnings fail the check too")
    ap.add_argument("--dark", action="store_true", help="emulate dark mode")
    ap.add_argument("--no-full-page", action="store_true", help="screenshot only the first screen")
    ap.add_argument("--no-scroll", action="store_true", help="don't scroll through the page first (lazy images further down go unchecked)")
    ap.add_argument("--browser", default="chromium", choices=["chromium", "firefox", "webkit"])
    ap.add_argument("--version", action="version", version=f"doesitclick {__version__}")
    ap.add_argument("--json", action="store_true", help="print the full JSON report instead of the summary")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to a legacy code page
        stream.reconfigure(encoding="utf-8", errors="replace")

    for option, value, least in (("--pages", args.pages, 1), ("--wait", args.wait, 0), ("--timeout", args.timeout, 1)):
        if value < least:
            ap.error(f"{option} must be {least} or more")
    sizes = list({v[0]: v for v in map(parse_viewport, args.viewports.split(","))}.values())
    for pattern in args.ignore:
        try:
            re.compile(pattern)
        except re.error as e:
            ap.error(f"--ignore {pattern!r} is not a valid pattern: {e}")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        cannot_run("Playwright is not installed. Run: pip install playwright && playwright install chromium")

    url, server = resolve_target(args.target, args.root)
    local = is_local(url)
    if args.click and not local:
        cannot_run("--click presses every button, which on a live site could submit forms or place orders. "
                   "It only runs on local files and localhost. Test a copy, or script the exact clicks you want.")
    out_dir = Path(args.out).resolve()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        cannot_run(f"Cannot use {out_dir} as the output folder: {e}")

    report = {"url": url, "results": []}
    if server and Path(args.target).expanduser().is_file() and is_fragment(Path(args.target).expanduser()):
        report["note"] = "HTML fragment: checked inside a plain page, without the site's theme styles or scripts"
    with sync_playwright() as p:
        try:
            browser = getattr(p, args.browser).launch()
        except Exception as e:  # noqa: BLE001
            cannot_run(f"Could not start {args.browser}. Try: playwright install {args.browser}\n{str(e).splitlines()[0]}")
        checker = Checker(p, browser, args, out_dir, local)
        def same_page(u):  # /blog/ and /blog/index.html are one page
            return re.sub(r"/index\.html?$", "/", urldefrag(u)[0])

        queue, seen, done, report["skipped"] = [url], {same_page(url)}, 0, []
        while queue and done < args.pages:
            current = queue.pop(0)
            slug = checker.prefix(current, url)
            for n, vp in enumerate(sizes):
                result, links = checker.check(current, vp, slug, (args.links or local) and n == 0)
                if "skipped" in result:
                    report["skipped"].append(f"{current}: {result['skipped']}")
                    break
                report["results"].append(result)
                for link in links:
                    if same_page(link) not in seen and not NOT_A_PAGE.search(urlsplit(link).path):
                        seen.add(same_page(link))
                        queue.append(link)
            else:
                done += 1
        report["pages_checked"], report["pages_not_checked"] = done, len(queue) if args.pages > 1 else 0
        if args.click:
            report["clicks"] = {}
            for vp in sizes:
                items, skipped = checker.click_all(url, vp)
                report["clicks"][vp[0]] = items
                if skipped:
                    items.append({"control": f"({skipped} more)", "result": f"unclear: only the first {MAX_CLICKS} were pressed"})
        browser.close()
    if server:
        server.shutdown()

    clicks = [c for items in report.get("clicks", {}).values() for c in items]
    load_failed = any("load_error" in r for r in report["results"])
    bad = any(r["problems"] for r in report["results"]) or any(c["result"].startswith("error") for c in clicks)
    soft = any(r["warnings"] for r in report["results"]) or any(c["result"][:4] in ("dead", "bloc") for c in clicks)
    report["ok"] = not (load_failed or bad or (args.strict and soft))
    (out_dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else summary(report, out_dir))
    sys.exit(2 if load_failed else 0 if report["ok"] else 1)


def summary(report, out_dir):
    count = len({(r["url"], w) for r in report["results"] for w in r["warnings"]})
    lines = [f"doesitclick: {'PASS' if report['ok'] else 'FAIL'}{f' with {count} warning(s)' if count else ''}  {report['url']}"]
    if report.get("note"):
        lines.append(f"note: {report['note']}")
    pages = {}
    for r in report["results"]:
        pages.setdefault(r["url"], []).append(r)
    for url, results in pages.items():
        lines.append(f"\n{url}")
        everywhere = len(results)
        found = {}  # finding -> sizes it was seen at, so shared findings print once
        for r in results:
            if "load_error" in r:
                found.setdefault(("PROBLEM", f"failed to load: {r['load_error']}"), []).append(r["viewport"])
            for level, key in (("PROBLEM", "problems"), ("warning", "warnings")):
                for t in r[key]:
                    found.setdefault((level, t), []).append(r["viewport"])
        for (level, text), at in sorted(found.items(), key=lambda kv: kv[0][0] != "PROBLEM"):
            lines.append(f"  {level} [{'all sizes' if len(at) == everywhere else ', '.join(at)}] {text}")
        if not found:
            lines.append("  nothing found")
        lines += [f"  screenshot: {s}" for r in results for s in r.get("screenshots", [])]
    for size, items in report.get("clicks", {}).items():
        lines.append(f"\nbuttons pressed at {size}:")
        lines += [f"  {c['control']!r}: {c['result']}" for c in items] or ["  none found"]
    lines += [f"\nskipped {s}" for s in report["skipped"]]
    if report["pages_not_checked"]:
        lines.append(f"\n{report['pages_not_checked']} more linked page(s) not checked: raise --pages")
    lines.append(f"\nfull report: {out_dir / 'report.json'}\nNow look at the screenshots: blank areas, unreadable text "
                 "and broken layout do not all show up here.")
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - exit code 1 must only ever mean "problems found"
        traceback.print_exc()
        cannot_run("doesitclick itself crashed. Please report it: https://github.com/aijacob/doesitclick/issues")
