"""The index as one HTML page with a filter box, readable on screen and printable."""

from html import escape

from .listing import indexed_books, key_title, legend, marked, rows


PAGE_STYLE = """
:root { color-scheme: light dark; --ink: #1b1f24; --soft: #5c6670; --line: #d9dee3; --paper: #fff; --mark: #0b57d0; }
@media (prefers-color-scheme: dark) {
  :root { --ink: #e6e8ea; --soft: #9aa4ae; --line: #343b43; --paper: #15181c; --mark: #8ab4f8; } }
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.45 system-ui, sans-serif; color: var(--ink); background: var(--paper); }
header { position: sticky; top: 0; background: var(--paper); border-bottom: 1px solid var(--line); padding: 12px 20px; }
h1 { font-size: 20px; margin: 0 0 8px; }
input { width: min(520px, 100%); padding: 8px 10px; font: inherit; color: inherit; background: transparent;
        border: 1px solid var(--line); border-radius: 6px; }
nav { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 2px 10px; }
nav a { color: var(--mark); text-decoration: none; }
main { padding: 8px 20px 60px; max-width: 1100px; }
.note { color: var(--soft); margin: 2px 0; font-size: 13px; }
h2 { font-size: 17px; margin: 22px 0 6px; border-bottom: 1px solid var(--line); }
.entries { columns: 2 340px; column-gap: 32px; }
p.e { margin: 0 0 3px; break-inside: avoid; padding-left: 14px; text-indent: -14px; overflow-wrap: anywhere; }
p.e.sub { margin-left: 14px; }
p.e b.t { font-weight: 600; }
p.e span { color: var(--soft); }
p.e span b { color: var(--ink); }
#none { display: none; color: var(--soft); margin-top: 20px; }
@media print { header { position: static; } input, nav { display: none; } body { font-size: 9pt; } }
"""
PAGE_SCRIPT = """
const box = document.getElementById('q'), none = document.getElementById('none');
const groups = [...document.querySelectorAll('section')];
box.addEventListener('input', () => {
  const words = box.value.toLowerCase().split(/\\s+/).filter(Boolean);
  let shown = 0;
  for (const group of groups) {
    let any = false;
    for (const entry of group.querySelectorAll('p.e')) {
      const hit = words.every(word => entry.dataset.k.includes(word));
      entry.hidden = !hit; any = any || hit; shown += hit;
    }
    group.hidden = !any;
  }
  none.style.display = shown ? 'none' : 'block';
});
"""


PRINT_LETTERS = "@media print { section + section { break-before: page; } }"


def write_html(stream, index, title, letter_pages=False):
    single = len(indexed_books(index)) <= 1
    groups = list(rows(index))
    out = stream.write
    out(f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title>'
        f"<style>{PAGE_STYLE}{PRINT_LETTERS if letter_pages else ''}</style></head><body>\n<header><h1>{escape(title)}</h1>"
        f'<input id="q" type="search" placeholder="Filter {len(index.entries)} headings" autofocus>\n<nav>')
    out("".join(f'<a href="#s{position}">{escape(letter)}</a>' for position, (letter, _) in enumerate(groups)))
    out("</nav></header>\n<main>\n")
    for line in legend(index):
        out(f'<p class="note">{escape(line)}</p>\n')
    if not single:
        for book in indexed_books(index):
            out(f'<p class="note"><b>{book.number}</b> — {escape(key_title(index, book))}</p>\n')
    for position, (letter, entries) in enumerate(groups):
        out(f'<section id="s{position}"><h2>{escape(letter)}</h2><div class="entries">\n')
        for entry, shown, nested in entries:
            refs = marked(entry, single)
            out(f'<p class="e{" sub" if nested else ""}" data-k="{escape(entry.heading.casefold(), quote=True)}" '
                f'title="{escape(entry.heading)}: {escape(entry.why)}"><b class="t">{escape(shown)}</b> '
                f"<span>{refs}</span></p>\n")
        out("</div></section>\n")
    out(f'<p id="none">No heading matches.</p>\n</main><script>{PAGE_SCRIPT}</script></body></html>\n')


# -- PDF ----------------------------------------------------------------------------------------
