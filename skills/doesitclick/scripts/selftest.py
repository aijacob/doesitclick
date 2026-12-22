#!/usr/bin/env python3
"""Self-test for doesitclick: builds small pages with known faults and checks each is
reported, and that sound pages are not. Run after changing doesitclick.py.
    python3 selftest.py"""
import gzip
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOL = Path(__file__).with_name("doesitclick.py")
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
# name, arguments, exit code, text that must appear, text that must not
CASES = [
    ("sound page passes", ["good"], 0, ["PASS", "nothing found"], ["PROBLEM", "warning"]),
    ("sound page passes --strict", ["good", "--strict"], 0, ["PASS"], []),
    ("script and console errors", ["script"], 1, ["boom", "undefinedFn is not defined"], []),
    ("--ignore", ["script", "--ignore", "boom", "--ignore", "undefinedFn"], 0, ["PASS"], []),
    ("broken lazy image", ["lazy"], 1, ["broken image", "HTTP 404", "desktop-3.png"], ["desktop-4.png"]),
    ("overflow names the culprit only", ["wide"], 1, ["scrolls sideways", "div#real"], ["marquee"]),
    ("clipped overflow is a warning", ["hidden"], 0, ["cut off", "div#cut"], ["scrolls sideways"]),
    ("right-to-left overflow", ["rtl", "--viewports", "desktop"], 1, ["div#real", "left edge"], []),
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
        (tmp / "block.html").write_text("<style>.a{color:red}</style><section class=a><h2>Block</h2></section>")
        (tmp / "my page #1.html").write_text(PAGES["good"])

        def run_case(case):
            n, (name, args, code, want, unwanted) = case
            run = subprocess.run([sys.executable, str(TOOL), *args, "--out", str(tmp / "out" / str(n))],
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
