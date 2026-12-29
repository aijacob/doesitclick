---
name: doesitclick
description: Test, screenshot and debug web pages and front-end code in a real headless browser with Playwright. Use whenever the user wants to test or check a web page, website, HTML/CSS/JS file, Elementor HTML block, web app, browser game or WebGL build (Unity, Godot, Phaser, three.js) or UI component; see whether buttons, forms, menus, links or navigation actually work; find console errors, broken links, broken images or blank pages; take screenshots at desktop and phone sizes; check a layout on mobile, in dark mode or in Arabic/RTL; or write and fix Playwright tests. Also use it to verify a page you just built or edited before handing it over, even if the user did not say "test". Checks whether a page works, not whether its design looks good.
license: Apache-2.0
---

# doesitclick

Reading code can't tell you that a button does nothing or that a layout breaks on a phone. Loading the page in a real browser can. Work in this order: run the checker, look at the screenshots, test the interactions that matter, report.

## 1. Run the checker

```bash
DIC=<skill-dir>/scripts/doesitclick.py
python3 $DIC page.html --out /tmp/dic                    # one page, desktop and phone
python3 $DIC ./site --pages 20 --out /tmp/dic            # follow links through a site
python3 $DIC block.html --out /tmp/dic                   # Elementor block or other HTML fragment
python3 $DIC ./app --click --out /tmp/dic                # also press every button (local only)
python3 $DIC ./WebGLBuild --wait-for "Loaded" --timeout 60000
python3 $DIC https://example.com --links --out /tmp/dic  # live site, read-only
```

Use a scratch folder for `--out` so screenshots don't land in the user's project. Uploaded files may be read-only: copy them before editing. Local files are served over `http://127.0.0.1`, because `file://` breaks modules, fetch and game builds.

**Problems fail the check.** Script and console errors, failed requests, 4xx/5xx, broken images (lazy ones included), broken same-site links, sideways scrolling with the element causing it, blank pages, a canvas that draws nothing, a missing viewport tag.

**Warnings need your judgement.** Controls covered by something else, content cut off at the screen edge, missing alt text, unlabelled fields and nameless buttons, tap targets under 24px, links to missing sections, duplicate ids, hosts that could not be reached. Check each one before you pass it on: a cookie banner covering a button until it is dismissed is not the same as a button nobody can ever press.

**Exit codes:** 0 clean, 1 problems, 2 a page failed to load, 3 the check could not run.

| Option | Use |
|---|---|
| `--viewports mobile,360x640,500x800:desktop` | Sizes. A short side of 500px or less is emulated as a phone; `:mobile`, `:tablet` or `:desktop` overrides that |
| `--root FOLDER` | For one file from a larger site, so `/css/style.css` style paths resolve. `../` paths work without it |
| `--pages N` | Follow same-site links and check up to N pages |
| `--links` | Look for 404s among same-site links (always on for local files) |
| `--click` | Press each button on a fresh load of the page; see section 3 |
| `--wait-for TEXT` | Wait for text on the page or in the console, up to `--timeout` ms |
| `--dark` | Dark mode |
| `--ignore REGEX` | Leave out a known, accepted finding. Tell the user what you ignored |
| `--strict` | Warnings fail too, useful in CI |
| `--no-scroll` | Don't scroll first, if scrolling disturbs the page |
| `--json` | Full report on stdout; it is always saved as `report.json`, with the console log |

## 2. Look at the screenshots

Open them with your image viewer every time. The checker can't see unreadable text, overlapping sections or a broken layout. Long pages come as numbered slices from top to bottom; look at the phone ones too.

## 3. Test interactions

`--click` is a fast sweep, not proof. Each button gets one of these results:

- **ok**: something happened. It does not mean the right thing happened.
- **error**: pressing it threw a script error.
- **dead**: nothing detectable happened. Usually a missing handler, but it can be right, for example an already selected tab.
- **blocked**: a pointer can't reach it.
- **unclear**: the page was already animating, so test it by hand.

It refuses live sites, because pressing everything could submit forms or place orders. It also stops data being sent to outside hosts, but a local app still talks to its own local backend, so don't run it against one holding data the user cares about.

For anything that matters (forms, menus, checkout, game start) write a short script and assert the outcome:

```python
import sys; sys.path.insert(0, "<skill-dir>/scripts")
from doesitclick import resolve_target
from playwright.sync_api import sync_playwright, expect

url, server = resolve_target("path/to/page.html")   # a URL works too; server is then None
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(**{k: v for k, v in p.devices["iPhone 13"].items() if k != "default_browser_type"})
    errors = []
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    page.get_by_role("button", name="Start").click()
    expect(page.get_by_text("Score: 0")).to_be_visible()
    page.screenshot(path="/tmp/dic/after-start.png")
    print("errors:", errors)
    browser.close()
if server:
    server.shutdown()
```

- Find elements the way a user would: `get_by_role`, `get_by_label`, `get_by_text`. Long CSS chains break when markup changes.
- `click()`, `fill()` and `expect()` wait by themselves. Use a fixed wait only for canvas and animation.
- Check the result, not the action. A click that doesn't throw hasn't necessarily worked.
- On a live site, get the user's go-ahead before submitting a form, placing an order or changing anything. Mock the request with `page.route` where you can.

More patterns (assertions, keyboard and mouse, uploads, mocked requests, tabs, tracing, TypeScript) are in `references/cheatsheet.md`.

## 4. Special cases

**Elementor blocks and fragments.** They are checked inside a plain page, without the site's theme CSS or scripts. A pass means the block works alone. Once it is placed, check the live page too.

**Arabic and RTL.** Sideways overflow is measured from the left edge automatically. Check mirrored icons, numbers and mixed text by eye.

**Live sites.** Whether they load depends on the session's network, so try before saying you can't. "Could not reach from here" is about this machine. A 403 may be bot protection or a proxy, so look at the screenshot before calling it a bug. If the site is blocked, say so and suggest running this skill, or Playwright MCP (`claude mcp add playwright npx @playwright/mcp@latest`), on the user's own computer. Never claim to have checked a site that didn't load.

**Canvas games and WebGL.** Point at the folder holding `index.html`, not `Build/`. Use `--wait-for` with a known log line, since builds can take 5 to 30 seconds. UI drawn inside the engine is invisible to locators: use `page.mouse.click(x, y)` and `page.keyboard`, then verify with screenshots and the console log. Rendering is in software, so ignore frame rate.

**Playwright missing (exit 3).** `pip install playwright && playwright install chromium`.

## 5. Test files the user keeps

Match their stack: `@playwright/test` with a `webServer` entry for JavaScript projects, `pytest-playwright` for Python. One behaviour per test, named after what the user cares about. Give complete files and the command to run them, run them yourself first, and say honestly which passed.

## 6. Report

- Lead with what is broken: exact error, where (page, screen size, after which action), likely cause in the code. Then briefly what works.
- Show the screenshots that matter.
- Only say something works if a test exercised it. Name what you couldn't test: logins, payments, live sites, real GPU performance.
- After fixing something, rerun the same check and say so.

If you change `scripts/doesitclick.py`, run `python3 scripts/selftest.py`. It must pass in full.
