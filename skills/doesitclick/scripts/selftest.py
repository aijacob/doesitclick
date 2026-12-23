#!/usr/bin/env python3
"""Self-test for doesitclick: builds small pages with known faults and checks each is
reported, and that sound pages are not. Run after changing doesitclick.py.
    python3 selftest.py"""
import gzip
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOL = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("doesitclick.py")).resolve()
HEAD = ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1"><title>t</title><link rel="icon" href="data:,">')
RTL = HEAD.replace('lang="en"', 'lang="ar" dir="rtl"')
PAGES = {
    "good": HEAD + '<h1>Good</h1><label>Name <input style="height:32px"></label><button style="padding:12px">Go</button><a href="#s">s</a><p id="s">s</p>',
    "script": HEAD + "<h1>x</h1><script>console.error('boom');undefinedFn()</script>",
    "lazy": HEAD + '<h1>x</h1><div style="height:9000px"></div><img loading="lazy" alt="x" src="missing.png">',
    "wide": HEAD + '<div style="overflow:hidden"><p id="marquee" style="width:3000px">m</p></div><div id="real" style="width:1500px">x</div>',
    "hidden": HEAD + '<style>body{overflow-x:hidden}</style><div id="cut" style="width:2000px">x</div>',
    "rtl": RTL + '<div id="real" style="width:1500px">x</div>',
    "blank": HEAD + '<div id="app"></div>',
    "canvas": HEAD + '<canvas width="1280" height="800"></canvas>',
    "drawn": HEAD + "<canvas id=c width=300 height=300></canvas><script>c.getContext('2d').fillRect(50,50,99,99);setTimeout(()=>console.log('Engine Loaded'),1500)</script>",
    "webgl": '<!doctype html><meta name=viewport content="width=device-width"><link rel="icon" href="data:,"><title>g</title><style>body{margin:0}canvas{width:100%}</style><canvas id=c></canvas><script>const g=c.getContext("webgl");g.enable(g.SCISSOR_TEST);let n=0;(function f(){g.scissor(0,0,300,150);g.clearColor(0,0,.3,1);g.clear(16384);g.scissor(n++%200,40,50,50);g.clearColor(1,0,0,1);g.clear(16384);requestAnimationFrame(f)})();setTimeout(()=>console.log("Loaded"),2000)</script>',
    "covered": HEAD + '<div style="position:relative"><button>Buy</button><div id="veil" style="position:absolute;inset:0"></div></div>',
    "sticky": HEAD + '<header style="position:fixed;top:0;left:0;right:0;height:90px;background:#ccc">h</header><button>Under header</button><div style="height:2000px"></div>',
    "skip": HEAD + '<a href="#m" style="position:absolute;width:1px;height:1px;overflow:hidden">Skip</a><h1 id="m">x</h1>',
    "forms": HEAD + '<h1>x</h1><input name="email"><button><svg width="30" height="30"></svg></button><a href="#gone">x</a><i id="d">a</i><i id="d">b</i>',
    "links": HEAD + '<h1>x</h1><a href="two.html">two</a> <a href="nope.html">nope</a>',
    "gz": HEAD + '<h1>x</h1><script src="a.js.gz"></script>',
    "outside": HEAD + '<h1>x</h1><script src="https://nothing-here.invalid/x.js"></script>',
    "buttons": HEAD + """<p id="o">.</p><button onclick="o.textContent='hi'">Works</button><button>Dead</button>
<button onclick="boom()">Crash</button><button onclick="fetch('https://nothing-here.invalid/f',{method:'POST'}).catch(()=>{})">Send</button>
<button onclick="let c=o.appendChild(document.createElement('canvas'))">Canvas</button><button onclick="alert(1)">Alert</button><button onclick="history.pushState(0,'','#x')">Route</button>""",
    "nometa": '<!doctype html><title>t</title><link rel="icon" href="data:,"><h1>x</h1>',
}
PAGES.update({
    "partial": HEAD + """<h1>x</h1><div id="o"></div><script>fetch('part.html').then(r=>r.text()).then(t=>{
if(t.includes('<title'))console.error('partial was wrapped');o.innerHTML=t})</script>""",
    "shadow": HEAD + """<my-app></my-app><script>customElements.define('my-app',class extends HTMLElement{connectedCallback(){
this.attachShadow({mode:'open'}).innerHTML='<h1>Hello</h1><p>From a web component</p>'}})</script>""",
    "shadowimg": HEAD + """<my-app></my-app><script>customElements.define('my-app',class extends HTMLElement{connectedCallback(){
this.attachShadow({mode:'open'}).innerHTML='<h1>Hello</h1><img alt="x" src="data:image/png;base64,AAAA">'}})</script>""",
    "cssart": HEAD + '<div style="width:200px;height:200px;background:linear-gradient(red,blue)"></div>',
    "pulse": HEAD + """<style>@keyframes p{50%{transform:scale(1.1)}}button{margin:40px;padding:14px;animation:p 1s infinite}</style>
<p id="o">.</p><button onclick="o.textContent='hi';history.pushState(0,'','#done')">Pulse</button>""",
    "noisy": HEAD + """<h1>x</h1><button>Dead</button><script>alert('hi');
fetch('https://nothing-here.invalid/a',{method:'POST'}).catch(()=>{});setInterval(()=>fetch('index.html'),150)</script>""",
    "quiet": HEAD + """<input type="file" id="f" hidden><audio id="a"></audio><button onclick="f.click()">Upload</button>
<button onclick="print()">Print</button><button onclick="navigator.clipboard.writeText('x').catch(()=>{})">Copy</button>
<button onclick="localStorage.setItem('k','v')">Remember</button><button onclick="a.play().catch(()=>{})">Play</button>
<a href="#">Placeholder</a><fieldset disabled><button>Off</button></fieldset>
<div role="tab" tabindex="0" onclick="boomTab()">Tab</div>""",
    "focus": HEAD + '<label>Name <input autofocus></label><button>Dead</button>',
    "form": HEAD + '<form><label>Mail <input type="email" required></label><button>Join</button></form>',
    "api": HEAD + "<h1>x</h1><script>fetch('http://localhost:9/api').catch(()=>{})</script>",
    "menu": HEAD + """<nav id="menu" style="position:fixed;top:0;left:100%;width:300px;height:100px">m</nav>
<div id="real" style="width:1500px">x</div>""",
    "offcanvas": HEAD + """<style>body{overflow-x:hidden}</style><h1>x</h1><div style="position:absolute;top:0;left:110vw;width:300px">menu</div>""",
    "zero": HEAD + '<h1>x</h1><a href="#0">Open</a>',
    "quirks": "<title>t</title><link rel=icon href='data:,'><h1>x</h1><div style='height:3000px'></div><img loading=lazy alt=x src=missing.png>",
    "gz404": HEAD + '<h1>x</h1><script src="gone.js.gz"></script>',
    "twice": HEAD + '<h1>x</h1><a href="./">home</a> <a href="a-b.html">1</a> <a href="a/b.html">2</a>',
    "decor": HEAD + '<h1>x</h1><img aria-hidden="true" src="data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA="><a href="#s" aria-hidden="true" tabindex="-1" style="display:block;height:30px"></a><p id="s">s</p>',
    "tree": HEAD + "<h1>x</h1>",
})


GIF = b"GIF89a\x01\x00\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02L\x01\x00;"


class Fixture(BaseHTTPRequestHandler):
    """A server that misbehaves in ways a folder of files cannot."""

    def do_GET(self):
        page = {"/slow": '<h1>Slow</h1><img alt="x" src="/hang">',
                "/start": '<h1>x</h1><a href="/file">file</a> <a href="/off">off</a>'}.get(self.path)
        if self.path == "/hang":
            time.sleep(8)
            page = "x"
        if self.path == "/off":  # another host name is another site
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/elsewhere")
            self.end_headers()
            return
        self.send_response(200 if page or self.path == "/file" else 500)
        self.send_header("Content-Type", "image/gif" if page == "x" else "text/html" if page else "application/octet-stream")
        if self.path == "/file":
            self.send_header("Content-Disposition", "attachment; filename=a.bin")
        self.end_headers()
        try:
            self.wfile.write(GIF if page == "x" else (HEAD + (page or "")).encode())
        except OSError:
            pass

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


# name, arguments, exit code, text that must appear, text that must not
CASES = [
    ("sound page passes", ["good"], 0, ["PASS", "nothing found"], ["PROBLEM", "warning"]),
    ("sound page passes --strict", ["good", "--strict"], 0, ["PASS"], []),
    ("script and console errors", ["script"], 1, ["boom", "undefinedFn is not defined"], []),
    ("--ignore", ["script", "--ignore", "boom", "--ignore", "undefinedFn"], 0, ["PASS"], []),
    ("broken lazy image", ["lazy"], 1, ["broken image", "HTTP 404", "desktop-3.png"], ["desktop-4.png"]),
    ("overflow names the culprit only", ["wide"], 1, ["scrolls sideways", "div#real"], ["marquee"]),
    ("clipped overflow is a warning", ["hidden"], 0, ["cut off", "div#cut"], ["scrolls sideways"]),
    ("right-to-left overflow", ["rtl"], 1, ["div#real", "left edge"], []),
    ("blank page", ["blank"], 1, ["page is blank"], []),
    ("canvas that draws nothing", ["canvas"], 1, ["one flat colour"], []),
    ("canvas that draws, --wait-for log", ["drawn", "--wait-for", "Engine Loaded"], 0, ["PASS"], ["flat colour"]),
    ("WebGL page is not blamed for screenshots", ["webgl", "--wait-for", "Loaded"], 0, ["nothing found"], []),
    ("--wait-for never seen", ["drawn", "--wait-for", "zzz", "--timeout", "2500"], 1, ["never saw"], []),
    ("covered button", ["covered"], 0, ["covered", "veil"], []),
    ("sticky header is not a cover", ["sticky"], 0, [], ["div#veil"]),
    ("hidden skip link is not a tap target", ["skip"], 0, ["nothing found"], []),
    ("forms, names, anchors, ids", ["forms"], 0, ["no label", "no readable name", "#gone", "more than once"], []),
    ("--strict fails on warnings", ["forms", "--strict"], 1, ["FAIL"], []),
    ("broken link", ["links"], 1, ["broken link: 404", "nope.html"], ["two.html 404"]),
    ("--pages follows links", ["links", "--pages", "5"], 1, ["two.html", "SecondPageError"], []),
    ("compressed build file", ["gz"], 0, ["gz ran"], []),
    ("blocked outside host is a warning", ["outside"], 0, ["could not reach from here"], ["PROBLEM"]),
    ("--click", ["buttons", "--click", "--viewports", "desktop"], 1,
     ["'Works': ok", "'Dead': dead", "'Crash': error", "'Send': ok: network request, tried to send data", "'Alert': ok: alert", "'Route': ok: changed the address"], []),
    ("missing viewport tag", ["nometa"], 1, ["zoomed-out"], []),
    ("missing viewport tag, desktop only", ["nometa", "--viewports", "desktop"], 0, ["PASS"], []),
    ("file that uses ../ assets", ["tree/blog/post.html"], 0, ["PASS"], ["404"]),
    ("--root for /absolute assets", ["tree/blog/abs.html", "--root", "tree"], 0, ["PASS"], ["404"]),
    ("--root must contain the page", ["good/index.html", "--root", "tree"], 3, ["not inside"], []),
    ("HTML fetched by a script is not wrapped", ["partial"], 0, ["PASS"], ["partial was wrapped"]),
    ("fragment with an svg title", ["svgblock.html"], 0, ["HTML fragment"], ["zoomed-out"]),
    ("web component is not blank", ["shadow"], 0, ["PASS"], ["page is blank"]),
    ("broken image inside a web component", ["shadowimg"], 1, ["broken image"], []),
    ("css-only drawing is not blank", ["cssart"], 0, ["PASS"], ["page is blank"]),
    ("--click on a pulsing button", ["pulse", "--click", "--viewports", "desktop"], 0, ["'Pulse': ok"], ["blocked"]),
    ("--click ignores what the page does by itself", ["noisy", "--click", "--viewports", "desktop"], 0, ["'Dead': dead"], ["'Dead': ok"]),
    ("--click sees invisible results", ["quiet", "--click", "--viewports", "desktop"], 1,
     ["'Upload': ok", "'Print': ok", "'Copy': ok", "'Remember': ok", "'Play': ok", "'Placeholder': dead", "'Tab': error"], ["'Off'"]),
    ("--click beside a focused field", ["focus", "--click", "--viewports", "desktop"], 0, ["'Dead': dead"], []),
    ("--click on a form that needs filling in", ["form", "--click", "--viewports", "desktop"], 0, ["'Join': ok"], []),
    ("--click with --wait-for a console line", ["drawnbutton", "--click", "--wait-for", "Engine Loaded", "--timeout", "20000", "--viewports", "desktop"], 0, ["'Go': ok"], []),
    ("local api that is down is a problem", ["api"], 1, ["request failed"], ["could not reach from here"]),
    ("fixed menu is not blamed for overflow", ["menu", "--viewports", "desktop"], 1, ["div#real"], ["nav#menu"]),
    ("off-canvas menu is not cut off content", ["offcanvas", "--viewports", "desktop"], 0, ["nothing found"], []),
    ("#0 is not a missing section", ["zero"], 0, [], ["does not exist"]),
    ("--no-scroll does not complain about lazy images", ["lazy", "--no-scroll"], 0, ["PASS"], ["finished loading"]),
    ("page without a doctype", ["quirks", "--viewports", "desktop"], 1, ["broken image"], ["stopped early"]),
    ("missing compressed file is a 404", ["gz404"], 1, ["HTTP 404"], ["DECODING"]),
    ("same page once, no screenshot overwritten", ["twice/index.html", "--pages", "9"], 0, ["a-b-html-desktop.png", "a-b-html-2-desktop.png"], ["home-desktop"]),
    ("hidden decoration is left alone", ["decor"], 0, ["nothing found"], []),
    ("file that is not a page", ["pic.svg"], 3, ["Not an HTML page"], []),
    ("slow image does not stop the check", ["{server}/slow", "--timeout", "4000", "--viewports", "desktop"], 0, ["still loading"], ["failed to load"]),
    ("downloads and other sites are not crawled", ["{server}/start", "--pages", "9", "--viewports", "desktop"], 0, ["PASS"], ["failed to load", "elsewhere"]),
    ("output folder that cannot be made", ["good", "--out", "pic.svg"], 3, ["pic.svg"], ["Traceback"]),
    ("numbers out of range", ["good", "--timeout", "-5"], 3, ["--timeout"], []),
    ("fragment", ["block.html"], 0, ["HTML fragment"], ["zoomed-out"]),
    ("file name with space and hash", ["my page #1.html"], 0, ["PASS"], []),
    ("custom sizes", ["good", "--viewports", "390x844,844x390,500x800:desktop"], 0, ["390x844-mobile", "844x390-mobile", "500x800-desktop"], []),
    ("--dark", ["good", "--dark"], 0, ["desktop-dark.png"], []),
    ("--click refused on live sites", ["https://example.com", "--click"], 3, ["only runs on local"], []),
    ("page that does not load", ["http://127.0.0.1:9"], 2, ["failed to load"], []),
    ("missing path", ["nothere"], 3, ["Not found"], []),
    ("folder without index.html", ["empty"], 3, ["No index.html"], []),
    ("bad viewport", ["good", "--viewports", "huge"], 3, ["Unknown viewport"], []),
    ("bad option", ["good", "--bogus"], 3, ["error"], []),
]


def main():
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, html in PAGES.items():
            (tmp / name).mkdir()
            (tmp / name / "index.html").write_text(html, encoding="utf-8")
        (tmp / "links/two.html").write_text(HEAD + "<h1>2</h1><a href='index.html'>back</a><script>throw new Error('SecondPageError')</script>")
        (tmp / "gz/a.js.gz").write_bytes(gzip.compress(b"console.warn('gz ran')"))
        (tmp / "empty").mkdir()
        (tmp / "partial/part.html").write_text("<p>part</p>")
        for d in ("tree/css", "tree/blog", "twice/a", "drawnbutton"):
            (tmp / d).mkdir()
        (tmp / "tree/css/s.css").write_text("h1{color:red}")
        (tmp / "tree/blog/post.html").write_text(HEAD + '<link rel="stylesheet" href="../css/s.css"><h1>x</h1><a href="../index.html">home</a>')
        (tmp / "tree/blog/abs.html").write_text(HEAD + '<link rel="stylesheet" href="/css/s.css"><h1>x</h1>')
        for f in ("a-b.html", "a/b.html"):
            (tmp / "twice" / f).write_text(HEAD + "<h1>x</h1>")
        (tmp / "drawnbutton/index.html").write_text(
            HEAD + "<button onclick='boot()'>Go</button><script>setTimeout(()=>{window.boot=()=>alert(1);console.log('Engine Loaded')},2500)</script>")
        (tmp / "svgblock.html").write_text("<section><svg width=40 height=40><title>Icon</title><circle r=20 /></svg><h2>Block</h2></section>")
        (tmp / "pic.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="90" height="90"><circle cx="40" cy="40" r="30" fill="red"/></svg>')
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        (tmp / "block.html").write_text("<style>.a{color:red}</style><section class=a><h2>Block</h2></section>")
        (tmp / "my page #1.html").write_text(PAGES["good"])

        def run_case(case):
            n, (name, args, code, want, unwanted) = case
            run = subprocess.run([sys.executable, str(TOOL), "--out", str(tmp / "out" / str(n)), *(a.replace("{server}", base) for a in args)],
                                 cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=240)
            text = run.stdout + run.stderr
            wrong = [f"exit {run.returncode}, wanted {code}"] if run.returncode != code else []
            wrong += [f"missing {w!r}" for w in want if w not in text]
            wrong += [f"should not mention {u!r}" for u in unwanted if u in text]
            return f"{'FAIL' if wrong else 'ok  '} {name}" + (f": {', '.join(wrong)}\n{text}" if wrong else "")

        with ThreadPoolExecutor(4) as pool:
            for line in pool.map(run_case, enumerate(CASES)):
                print(line, flush=True)
                failed += line.startswith("FAIL")
    print(f"\n{len(CASES) - failed} of {len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
