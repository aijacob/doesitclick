# Changelog

## Unreleased

- The license is now Apache 2.0 instead of MIT, with a NOTICE file that credits Athul Iyju Jacob. Versions already released stay under MIT.

## 1.1.0

Fixed, wrong results:

- Pages built from web components, or drawn only with CSS, were reported as blank.
- Pulsing or otherwise animated buttons were reported as blocked.
- Dead buttons were reported as ok when the page polled a server, showed a dialog on load, sent analytics, or had a focused text field.
- Dead buttons were reported as unclear on any page with a form field.
- Buttons that copy, print, play, save to browser storage or open a file picker were reported as dead.
- Links to a bare `#` were reported as ok.
- A local API that was down was reported as a network limit instead of a problem.
- `../` paths failed when checking one file from a larger site.
- Elementor blocks containing an SVG title were treated as full pages, and HTML fetched by a script was wrapped in a page.
- Closed off-canvas menus were blamed for overflow or reported as cut off.
- The element causing sideways scroll on right-to-left phone layouts was not named.
- `#0` links and hidden decoration raised warnings.

Fixed, running:

- One slow image or script made the whole page fail to load.
- `--click` with `--wait-for` a console line waited for the full timeout on every button.
- `--pages` followed links that redirect to other sites, failed on downloads, checked `/` and `/index.html` twice, and could overwrite one page's screenshots with another's.
- Screenshots were taken after the checks had scrolled carousels.
- Crashes and unusable output folders exited with 1, which means "problems found". They now exit with 3.
- The GitHub Action replaced the workflow's Python version.

Added: `--root`, for a page that uses `/absolute` paths. More controls are pressed, including tabs, switches and menu items.

## 1.0.0

First release: agent skill, Claude Code plugin, command line tool and GitHub Action.
