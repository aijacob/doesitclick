<p align="center"><img src="docs/banner.png" alt="doesitclick: press every button, load every page, see what breaks" width="100%"></p>

<p align="center">
  <a href="LICENSE"><img alt="Apache 2.0 license" src="https://img.shields.io/badge/license-Apache_2.0-ffd43b?style=flat-square&labelColor=17150f"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-ffd43b?style=flat-square&labelColor=17150f">
  <img alt="Runs on Playwright" src="https://img.shields.io/badge/runs%20on-Playwright-ffd43b?style=flat-square&labelColor=17150f">
  <img alt="Agent Skill" src="https://img.shields.io/badge/agent%20skill-Claude%20Code%20%7C%20claude.ai%20%7C%20Codex%20%7C%20Cursor-ffd43b?style=flat-square&labelColor=17150f">
  <a href="https://github.com/aijacob/doesitclick/actions"><img alt="ci" src="https://img.shields.io/github/actions/workflow/status/aijacob/doesitclick/ci.yml?branch=main&style=flat-square&label=ci&labelColor=17150f"></a>
</p>

# doesitclick

**Your coding agent says the page is done. Does it click?** doesitclick opens the page in a real browser, presses every button on it, checks it at desktop and phone size, and tells you what is broken. Use it as an agent skill, from the command line, or in GitHub Actions.

```bash
pip install playwright && playwright install chromium
git clone https://github.com/aijacob/doesitclick
python3 doesitclick/skills/doesitclick/scripts/doesitclick.py my-page.html --click
```

Here it is on [a small shop page](examples/broken-shop.html) with five faults planted in it. In the source, all four buttons look fine.

<p align="center"><img src="docs/terminal.png" alt="doesitclick output: a missing image, a table that makes phones scroll sideways, a covered Share button, a Checkout button that crashes and a Save button that does nothing" width="92%"></p>

## What it finds

| Problems, which fail the check | Warnings, for you to judge |
|---|---|
| Buttons that throw an error | Buttons that do nothing |
| Script and console errors | Controls covered by something else |
| Failed requests and 4xx/5xx responses | Content cut off at the screen edge |
| Broken links within the site | Missing alt text, unlabelled fields, nameless buttons |
| Broken images, including lazy-loaded ones | Tap targets under 24px |
| Pages that scroll sideways, and the element causing it | Links to sections that don't exist |
| Blank pages, and a canvas that draws nothing | Duplicate ids |
| No viewport tag on phones | Outside hosts it couldn't reach |

Every run also saves screenshots at each size. Long pages are cut into slices, so you or your agent can read them.

## Install

### Claude Code

```bash
claude plugin marketplace add aijacob/doesitclick
claude plugin install doesitclick@doesitclick
```

Then ask *"does this page work on mobile?"*, *"test the buttons on index.html"* or *"check the site before I ship it"*.

### claude.ai

Zip the `skills/doesitclick` folder and upload it in the Skills section of your settings.

### Codex, Cursor and other agents

```bash
npx skills add aijacob/doesitclick
```

For any other agent, copy `skills/doesitclick/` into its skills folder.

## Command line

```bash
python3 doesitclick.py index.html                     # one page, desktop and phone
python3 doesitclick.py ./site --pages 20              # follow links through a site
python3 doesitclick.py ./app --click                  # press every button
python3 doesitclick.py site/blog/post.html --root site   # a page that uses /absolute paths
python3 doesitclick.py block.html                     # an Elementor block or other fragment
python3 doesitclick.py http://localhost:5173          # your dev server
python3 doesitclick.py https://example.com --links    # a live site, without pressing anything
python3 doesitclick.py ./WebGLBuild --wait-for "Loaded" --timeout 60000
python3 doesitclick.py index.html --viewports mobile,360x640,500x800:desktop --dark
```

| Exit code | Meaning |
|---:|---|
| 0 | No problems |
| 1 | Problems found |
| 2 | A page failed to load |
| 3 | The check couldn't run, for example because of a wrong path |

`--strict` makes warnings fail too, `--ignore REGEX` drops a finding you've accepted, and `--json` prints the full report. `--help` lists the rest.

## GitHub Action

```yaml
name: pages
on: [pull_request]
jobs:
  doesitclick:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: aijacob/doesitclick@v1.1.0
        with:
          target: ./public
          pages: 20
          click: true
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: screenshots
          path: doesitclick-out
```

The report goes to the job summary.

## How the button test works

Each button gets a freshly loaded page, so one press can't affect the next. doesitclick watches for script errors, page changes, navigation, dialogs, downloads, requests and pixels that moved. It also notices jobs that leave no trace on the page, such as copying, printing, saving to browser storage or opening a file picker. Then it gives a verdict:

| Verdict | Meaning |
|---|---|
| ok | Something happened. Whether it was the right thing is for a real test to say |
| error | The press threw a script error |
| dead | Nothing happened that doesitclick can detect |
| blocked | A pointer can't reach the button |
| unclear | The page was already animating, so check by hand |

It presses the first 40 buttons on the page and refuses to press anything on a live site, where that could submit a form or place an order. Data sent to outside hosts is stopped. A local app still talks to its own backend, so don't point `--click` at a database you care about.

## Made for the awkward pages

- Elementor blocks and other HTML fragments, with no `<html>` around them, are checked inside a plain page.
- On Arabic and other right-to-left pages, overflow is measured from the correct side.
- For browser games, compressed `.br` and `.gz` build files are served with the right headers, and `--wait-for` waits for a console line. Buttons drawn inside a canvas can't be found automatically.
- Web components are checked inside their open shadow roots.

## What it doesn't do

It won't tell you whether a design looks good or a checkout charges the right amount. For that, the skill shows your agent how to write a proper Playwright test, with [a cheatsheet](skills/doesitclick/references/cheatsheet.md) to work from. Chromium is the tested browser. `--browser firefox` and `--browser webkit` exist but haven't been tested yet.

## Contributing

Found a false alarm or a miss? [Open an issue](https://github.com/aijacob/doesitclick/issues/new/choose) with the smallest page that shows it. The self-test covers 63 cases, each a page that must be flagged or left alone:

```bash
python skills/doesitclick/scripts/selftest.py
```

## Author

Built by **[Athul Iyju Jacob](https://athuliyjujacob.com)**. Also by him: [unbot](https://github.com/aijacob/unbot), a linter for writing that sounds like a bot, and [preflight](https://github.com/aijacob/preflight), a security check to run before launch.

[Apache 2.0](LICENSE) © 2026 Athul Iyju Jacob

**Using doesitclick in your own project?** If you share it or something built on it, keep the [NOTICE](https://github.com/aijacob/doesitclick/blob/main/NOTICE) file with it, as the license asks. A visible credit is optional and always welcome:

```md
[![Made with doesitclick](https://img.shields.io/badge/made_with-doesitclick-ffd43b)](https://github.com/aijacob/doesitclick)
```
