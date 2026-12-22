# Contributing

Bug reports with a small HTML page that reproduces the problem are the most useful thing you can send.

- `doesitclick.py` stays one file. Playwright is its only dependency.
- A false alarm costs more than a miss, because people stop reading a tool that cries wolf. When you add a check, add a page it must flag and a sound page it must leave alone.
- Tests live in `skills/doesitclick/scripts/selftest.py`. Add your pages to `PAGES`, the expected result to `CASES`, then run:

```bash
python skills/doesitclick/scripts/selftest.py
```

Every case has to pass on Linux, macOS and Windows.
