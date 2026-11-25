"""Self-contained study index for local browsers."""

from html import escape
from itertools import groupby


HEADER = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Study index</title>
<style>
  :root { color-scheme: light; font: 16px/1.5 system-ui, sans-serif; color: #182538; background: #f4f6fa }
  body { max-width: 66rem; margin: 0 auto; padding: 2rem 1rem }
  header { margin-bottom: 1.75rem }
  h1 { font-size: 2.5rem; margin: 0 0 .8rem }
  label { display: block; font-weight: 600; margin-bottom: .35rem }
  input { width: min(100%, 38rem); box-sizing: border-box; font: inherit; padding: .65rem .8rem;
          border: 1px solid #596a80; border-radius: .4rem }
  .scope { display: inline-flex; gap: .45rem; align-items: center; margin-top: .5rem; font-weight: 400 }
  .scope input { width: auto }
  #count { margin: .55rem 0 0; color: #455974 }
  article { padding: .8rem 1rem; border: 1px solid #cfdaea; border-radius: .45rem;
            background: #fff; margin-bottom: .65rem; overflow-wrap: anywhere }
  h2 { font-size: 1.1rem; margin: 0 0 .25rem }
  ul { padding-left: 1.25rem; margin: .25rem 0 }
  a { color: #164c90 }
  a:focus-visible, input:focus-visible, summary:focus-visible { outline: 3px solid #205ac0; outline-offset: 2px }
  summary { cursor: pointer; color: #455974 }
  details { margin: .15rem 0 .4rem }
  blockquote { margin: .2rem 0 .2rem .15rem; border-left: 2px solid #cfdaea; padding-left: .65rem }
  .page-text { white-space: pre-wrap }
  small { color: #455974 }
  @media print {
    :root { background: white; font-size: 10pt }
    body { padding: 0; max-width: none }
    header { margin: 0 0 .4rem }
    h1 { font-size: 18pt }
    form, #count, details, .extra, #pages { display: none }
    #index[hidden] { display: block }
    main { columns: 2; column-gap: 1.1rem }
    article { border: 0; padding: 0; margin: 0 0 .45rem; break-inside: avoid }
    h2 { font-size: 10pt }
    a { color: inherit; text-decoration: none }
  }
</style>
</head>
<body>
<header>
  <h1>Study index</h1>
  <form role="search">
    <label for="query">Search topics, identifiers, or evidence</label>
    <input id="query" type="search" autocomplete="off">
    <div><label class="scope"><input id="full-text" type="checkbox"> Search full page text</label></div>
  </form>
  <p id="count" role="status"></p>
</header>
<main>
<section id="index" aria-label="Index entries">
"""

FOOTER = """</section></main>
<script>
  const query = document.querySelector('#query');
  const count = document.querySelector('#count');
  const fullText = document.querySelector('#full-text');
  const index = document.querySelector('#index');
  const pages = document.querySelector('#pages');
  const pageEntries = Array.from(pages.querySelectorAll('article'), node => (
    { node, text: node.textContent.toLowerCase() }
  ));
  const entries = Array.from(index.querySelectorAll('article'), article => {
    const heading = article.querySelector('h2').textContent.toLowerCase();
    const references = Array.from(article.querySelectorAll('li'), node => (
      {node, text: node.textContent.toLowerCase()}
    ));
    return {article, heading, references};
  });
  function showInOrder(section, results) {
    const ordered = document.createDocumentFragment();
    for (const {article} of results) ordered.append(article);
    section.prepend(ordered);
  }
  function filter() {
    const words = query.value.toLowerCase().trim().split(/\\s+/).filter(Boolean);
    const phrase = words.join(' ');
    index.hidden = fullText.checked;
    pages.hidden = !fullText.checked;
    let hits = 0;
    if (fullText.checked) {
      for (const {article, references} of entries) {
        article.hidden = false;
        for (const [rank, {node}] of references.entries()) {
          node.hidden = false;
          node.classList.toggle('extra', rank >= 3);
        }
      }
      for (const {node, text} of pageEntries) {
        const visible = words.every(word => text.includes(word));
        node.hidden = !visible;
        hits += Number(visible);
      }
      showInOrder(index, entries);
      count.textContent = `${hits} ${hits === 1 ? 'page' : 'pages'}`;
      return;
    }
    const ranked = [[], [], [], []];
    for (const entry of entries) {
      const {article, heading, references} = entry;
      let matches = 0;
      for (const {node, text} of references) {
        const visible = words.every(word => heading.includes(word) || text.includes(word));
        node.hidden = !visible;
        matches += Number(visible);
        node.classList.toggle('extra', matches > 3);
      }
      article.hidden = matches === 0;
      hits += Number(matches > 0);
      if (matches > 0) {
        let rank = 3;
        if (heading === phrase) rank = 0;
        else if (heading.includes(phrase)) rank = 1;
        else if (words.every(word => heading.includes(word))) rank = 2;
        ranked[rank].push(entry);
      }
    }
    showInOrder(index, ranked.flat());
    count.textContent = `${hits} ${hits === 1 ? 'entry' : 'entries'}`;
  }
  document.querySelector('form').addEventListener('submit', event => event.preventDefault());
  query.addEventListener('input', filter);
  fullText.addEventListener('change', filter);
  filter();
</script>
</body>
</html>
"""


def locator(row):
    label = row["printed_label"]
    text = f'{row["volume"]} PDF p. {row["physical_page"]}'
    if label:
        text += f" (printed {label})"
    if row["label_status"] in {"ambiguous", "conflict", "uncertain"}:
        text += " [verify printed label]"
    return text


def page_link(row):
    label = escape(locator(row))
    uri = row["page_uri"]
    return f'<a href="{escape(uri, quote=True)}">{label}</a>' if uri.startswith("file:") else label


def write_html(stream, rows, pages, *, commands=False, command_link=False):
    header = HEADER
    if commands:
        header = (header.replace("Study index", "Command index")
                  .replace("Search topics, identifiers, or evidence", "Search commands or source references")
                  .replace('<div><label class="scope">', '<div hidden><label class="scope">'))
    elif command_link:
        header = header.replace("<h1>Study index</h1>",
                                '<h1>Study index</h1>\n  <p><a href="command-index.html">Command index</a></p>')
    stream.write(header)
    if commands and not rows:
        stream.write("<p>No supported commands found.</p>\n")
    for term, references in groupby(rows, key=lambda row: row["term"]):
        heading = f'<code style="white-space:pre-wrap">{escape(term)}</code>' if commands else escape(term)
        stream.write(f"<article><h2>{heading}</h2><ul>\n")
        for rank, row in enumerate(references, 1):
            link = page_link(row)
            review = " · verify against the source" if row.get("needs_review") else ""
            metadata = escape(f'{row["role"]} · {row["source"]} · {row["methods"]}{review}')
            extra = ' class="extra"' if rank > 3 and not commands else ""
            stream.write(f"<li{extra}>{link}<details><summary>Evidence</summary>"
                         f"<blockquote>{escape(row['evidence'])}</blockquote>"
                         f"<small>{metadata}</small></details></li>\n")
        stream.write("</ul></article>\n")
    stream.write('</section><section id="pages" aria-label="Page text" hidden>\n')
    for page in pages:
        stream.write(f"<article><h2>{page_link(page)}</h2><details><summary>Page text</summary>"
                     f"<div class=\"page-text\">{escape(page['text'])}</div></details></article>\n")
    stream.write(FOOTER)
