"""Render short PR flows with the same Chrome installation as tests.verify."""
import argparse
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright


STYLE = """
body { margin:0; background:#121317; color:#fafafa; font:21px/1.35 "Segoe UI",sans-serif; }
main { padding:36px 42px 42px; }
header, h2 { color:#ff936d; font-size:17px; font-weight:700; letter-spacing:2px; text-transform:uppercase; }
h1 { font-size:36px; line-height:1.2; margin:9px 0 0; }
h2 { margin:27px 0 -4px; }
section:first-of-type h2 { color:#bdbec9; }
section:last-of-type h2 { color:#ff936d; }
.flow { display:flex; gap:44px; margin-top:21px; }
article { position:relative; flex:1; min-width:0; padding:21px; border-radius:14px;
          background:#212329; border:1px solid #42444c; }
article + article::before { content:"→"; position:absolute; left:-45px; width:44px;
          text-align:center; top:50%; transform:translateY(-50%); color:#ff936d; font-size:32px; }
section:last-of-type article:last-child { background:#33241f; border-color:#d77753; }
h3 { font-size:23px; margin:0; }
p { color:#d0d1da; margin:9px 0 0; }
main { overflow-wrap:anywhere; }
"""


def row(label, steps):
    cards = []
    for step in steps:
        title, _, detail = step.partition("|")
        note = f"<p>{escape(detail)}</p>" if detail else ""
        cards.append(f"<article><h3>{escape(title)}</h3>{note}</article>")
    heading = f"<h2>{label}</h2>" if label else ""
    return f'<section>{heading}<div class="flow">{"".join(cards)}</div></section>'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True)
    parser.add_argument("--output", type=Path, required=True, help="Folder for the generated PNG")
    for key in ("step", "before", "after"):
        parser.add_argument(f"--{key}", action="append", metavar="TITLE|DETAIL",
                            help="Repeat for each card in this row")
    args = parser.parse_args()
    if args.step and not (args.before or args.after):
        name, rows = "changes", [("", args.step)]
    elif args.before and args.after and not args.step:
        name, rows = "architecture", [("Before", args.before), ("After", args.after)]
    else:
        parser.error("Provide --step or both --before and --after.")
    for _, steps in rows:
        if not 2 <= len(steps) <= 4 or any(not step.partition("|")[0].strip() for step in steps):
            parser.error("Use two to four named steps per row.")
    content = "".join(row(label, steps) for label, steps in rows)
    document = (f"<!doctype html><style>{STYLE}</style><main><header>Fretline / {name}</header>"
                f"<h1>{escape(args.title)}</h1>{content}</main>")
    path = args.output / f"{name}.png"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1200, "height": 800}, device_scale_factor=1.5)
        page.set_content(document)
        page.locator("main").screenshot(path=path)
        browser.close()
    print(path)


if __name__ == "__main__":
    main()
