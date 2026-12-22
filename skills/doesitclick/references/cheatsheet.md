# Playwright cheatsheet (Python sync API)

Contents: locators · assertions · actions · keyboard & mouse · waiting · screens & devices · network mocking · files · tabs & dialogs · debugging · Node/TypeScript equivalents

## Locators

```python
page.get_by_role("button", name="Save")          # buttons, links, headings, checkboxes...
page.get_by_role("heading", level=1)
page.get_by_role("link", name="About", exact=True)
page.get_by_label("Password")                    # form fields by their <label>
page.get_by_placeholder("Search")
page.get_by_text("Welcome back")                 # substring match by default
page.get_by_alt_text("Company logo")
page.get_by_test_id("cart-count")                # data-testid="cart-count"
page.locator("#menu .item")                      # CSS when nothing better exists

# Narrowing
page.get_by_role("listitem").filter(has_text="Apples")
page.locator(".card").nth(2)                     # third match
page.locator(".card").first / .last
dialog = page.get_by_role("dialog"); dialog.get_by_role("button", name="OK")
page.locator(".row").count()
page.locator(".row").all_inner_texts()
```

## Assertions (auto-retry until timeout, default 5s)

```python
from playwright.sync_api import expect
expect(locator).to_be_visible() / to_be_hidden()
expect(locator).to_have_text("Exact") / to_contain_text("part")
expect(locator).to_have_value("typed text")
expect(locator).to_have_count(3)
expect(locator).to_be_enabled() / to_be_disabled() / to_be_checked()
import re
expect(locator).to_have_class(re.compile("active"))
expect(locator).to_have_attribute("href", "/about")
expect(locator).to_have_css("color", "rgb(255, 0, 0)")
expect(page).to_have_url(re.compile(r".*/dashboard"))
expect(page).to_have_title("Home")
expect(locator).not_to_be_visible()              # negate any assertion
expect(locator).to_be_visible(timeout=15000)     # longer wait
```

## Actions

```python
loc.click(); loc.dblclick(); loc.click(button="right"); loc.hover()
loc.fill("text")                 # replaces the value
loc.press_sequentially("abc", delay=50)   # types key by key (for live-search inputs)
loc.check(); loc.uncheck()
loc.select_option("blue")        # <select> by value or label
loc.scroll_into_view_if_needed()
loc.drag_to(other_loc)
loc.focus(); loc.blur()
```

## Keyboard & mouse (games, canvas, shortcuts)

```python
page.keyboard.press("Enter"); page.keyboard.press("Control+A")
page.keyboard.down("ArrowRight"); page.wait_for_timeout(500); page.keyboard.up("ArrowRight")
page.keyboard.type("hello")
box = page.locator("canvas").bounding_box()      # {'x','y','width','height'}
page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
page.mouse.move(100, 200); page.mouse.down(); page.mouse.move(300, 200, steps=10); page.mouse.up()
page.mouse.wheel(0, 600)                          # scroll
page.touchscreen.tap(x, y)                        # needs has_touch=True context
```

## Waiting (prefer assertions; use these when needed)

```python
page.wait_for_load_state("networkidle")          # no requests for 500ms; can hang on polling pages
page.wait_for_url("**/done")
loc.wait_for(state="visible")                    # attached | detached | visible | hidden
page.wait_for_function("() => window.gameReady === true", timeout=30000)
with page.expect_response(lambda r: "/api/save" in r.url) as resp: loc.click()
print(resp.value.status)
with page.expect_console_message(lambda m: "Ready" in m.text): page.goto(url)
```

## Screens, devices, dark mode

```python
ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
ctx = browser.new_context(**p.devices["iPhone 13"])        # also "Pixel 7", "iPad Pro 11"
ctx = browser.new_context(color_scheme="dark", locale="ar-AE", timezone_id="Asia/Dubai")
page.set_viewport_size({"width": 1280, "height": 800})
page.emulate_media(reduced_motion="reduce")
page.screenshot(path="full.png", full_page=True)
loc.screenshot(path="element.png")
page.screenshot(path="clip.png", clip={"x": 0, "y": 0, "width": 600, "height": 400})
```

Layout check in JS:
```python
page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")  # sideways scroll?
page.evaluate("getComputedStyle(document.querySelector('h1')).fontSize")
```

## Network mocking (test without a real backend)

```python
page.route("**/api/scores", lambda route: route.fulfill(json=[{"name": "Ali", "score": 42}]))
page.route("**/api/save", lambda route: route.fulfill(status=500, body="error"))   # test error states
page.route("**/*.{png,jpg}", lambda route: route.abort())                          # block images
page.route("**/*", lambda route: route.continue_())                                # pass through
```

## Files

```python
page.get_by_label("Upload").set_input_files("photo.png")       # or a list, or [] to clear
with page.expect_download() as dl: page.get_by_text("Export").click()
dl.value.save_as("export.csv")
```

## Tabs, popups, dialogs

```python
with page.expect_popup() as pop: page.get_by_text("Open in new tab").click()
new_page = pop.value; new_page.wait_for_load_state()
page.on("dialog", lambda d: d.accept())        # alert/confirm/prompt; register BEFORE the click
```

## Debugging

```python
page.content()                                   # full HTML after scripts ran
loc.inner_text(); loc.inner_html(); loc.get_attribute("src")
page.evaluate("() => window.someVar")
ctx.tracing.start(screenshots=True, snapshots=True); ...; ctx.tracing.stop(path="trace.zip")
# trace.zip opens at trace.playwright.dev or with `playwright show-trace trace.zip` (user's machine)
ctx = browser.new_context(record_video_dir="videos/")   # video saved when context closes
```

Common failures:
- `Timeout ... waiting for locator`: the element never appeared or the locator is wrong. Screenshot at that moment and print `page.content()`.
- `strict mode violation`: locator matched several elements. Narrow it with `filter`, `nth`, or a more specific role/name.
- `Element is not visible / is outside of the viewport / intercepts pointer events`: something covers it (cookie banner, overlay, sticky header) or it is off-screen. Look at a screenshot.
- `net::ERR_NAME_NOT_RESOLVED` in Claude.ai: this session's network settings block that site. Local pages still work.

## Node / TypeScript (@playwright/test) equivalents

```ts
import { test, expect } from '@playwright/test';

test('start button resets the score', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Start' }).click();
  await expect(page.getByText('Score: 0')).toBeVisible();
});
```

```ts
// playwright.config.ts
import { defineConfig, devices } from '@playwright/test';
export default defineConfig({
  testDir: './tests',
  use: { baseURL: 'http://localhost:5173', trace: 'on-first-retry' },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['iPhone 13'] } },
  ],
  webServer: { command: 'npm run dev', url: 'http://localhost:5173', reuseExistingServer: true },
});
```

Naming differs only in case: `get_by_role` → `getByRole`, `to_be_visible` → `toBeVisible`, and every action is `await`ed. Run with `npx playwright test`; `npx playwright test --ui` opens the interactive runner; `npx playwright codegen <url>` records clicks into code (user's machine, needs a display).
