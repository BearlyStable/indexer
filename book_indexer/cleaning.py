"""In-memory overlay cleaning adapted from the standalone pdf_cleaner."""

import re


CLEANING_VERSION = 3

FORM = re.compile(rb"q\s+/(?P<name>[^\s/]+)\s+Do\s+Q\s+")
PLACED_FORM = re.compile(
    rb"(?m)^q\s+(?:[-+\d.]+\s+){6}cm\s+/(?P<name>[^\s/]+)\s+Do\s+Q\s+"
)
NUMBER = rb"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
LITERAL = rb"\((?:[^()\\]|\\[\s\S])*\)"
MATRIX = rb"q\s+(?:" + NUMBER + rb"\s+){6}cm\s+"
FONT = rb"BT\s+/[^\s/]+\s+" + NUMBER + rb"\s+Tf\s+"
OUTLINED_TEXT = (
    MATRIX + rb"(?:" + NUMBER + rb"\s+){3}RG\s+" + NUMBER
    + rb"\s+w\s+" + FONT + rb"1 Tr\s+0 0 Td\s+" + LITERAL
    + rb"\s*Tj\s+" + NUMBER + rb"\s+w\s+ET\s+Q\s*"
)
HIDDEN_TEXT = MATRIX + FONT + rb"3 Tr\s+0 0 Td\s+" + LITERAL + rb"\s*Tj\s+ET\s+Q\s*"
FOOTER = (
    MATRIX + FONT + rb"0 0 Td\s+\[\s*(?:" + LITERAL + rb"|" + NUMBER
    + rb"|\s)+\]\s*TJ\s+ET\s+Q\s*"
)
TEXT_WRAPPER = re.compile(OUTLINED_TEXT + rb"(?:" + HIDDEN_TEXT + rb"){6}")
STAMP = re.compile(r"Licensed (?:To|For): .+ <[^<>\s]+@[^<>\s]+> .+", re.I)


def license_overlay(page):
    """Recognize a repeated license overlay appended to a full-page form."""
    if len(page.get_contents()) != 1:
        return None
    content = page.read_contents()
    body = FORM.match(content)
    if not body:
        return None
    placed = PLACED_FORM.search(content, body.end())
    if (not placed or not TEXT_WRAPPER.fullmatch(content, body.end(), placed.start())
            or not re.fullmatch(FOOTER, content[placed.end():])):
        return None

    forms = {name.encode("ascii"): (xref, bounds)
             for xref, name, parent, bounds in page.get_xobjects()
             if parent == 0 and name.isascii()}
    body_form = forms.get(body["name"])
    overlay_form = forms.get(placed["name"])
    if len(forms) != 2 or not body_form or not overlay_form or body_form[0] == overlay_form[0]:
        return None
    if tuple(page.rect) != body_form[1]:
        return None

    stamps = [line.strip() for line in page.get_text().splitlines()
              if STAMP.fullmatch(line.strip())]
    if len(stamps) != 2 or stamps[0] != stamps[1]:
        return None
    resource_type, resource = page.parent.xref_get_key(page.xref, "Resources")
    if resource_type != "xref":
        return None
    resource_xref = int(resource.split()[0])
    kind, dictionary = page.parent.xref_get_key(resource_xref, "XObject")
    if kind != "dict" or len(re.findall(r"/[^\s/<>]+\s+\d+\s+\d+\s+R", dictionary)) != 2:
        return None

    surviving_form = f"<< /{body['name'].decode('ascii')} {body_form[0]} 0 R >>"
    resources = resource_xref, surviving_form
    signature = content[body.end():], overlay_form[0], stamps[0]
    return content[:body.end()], signature, resources


def remove_license_overlay(document):
    scanned = [license_overlay(page) for page in document]
    unmatched = [index for index, candidate in enumerate(scanned) if candidate is None]
    if not scanned or unmatched and (len(unmatched) != 1 or unmatched[0] > 1 or len(scanned) < 4):
        return 0
    candidates = [(index, candidate) for index, candidate in enumerate(scanned) if candidate is not None]
    signature = candidates[0][1][1]
    if any(candidate[1] != signature for _, candidate in candidates):
        return 0

    # Individual volumes can have one unwrapped cover or front-matter page.
    for number, (body, _, (resource, surviving_form)) in candidates:
        page = document[number]
        document.update_stream(page.get_contents()[0], body)
        replacement = document.get_new_xref()
        document.update_object(replacement, document.xref_object(resource))
        document.xref_set_key(replacement, "XObject", surviving_form)
        document.xref_set_key(page.xref, "Resources", f"{replacement} 0 R")
        if signature[2] in page.get_text():
            raise ValueError("Repeated license stamp remained after removing its overlay")
    return len(candidates)


def clean_for_index(document):
    """Remove supported overlays from the open PDF, without writing any PDF."""
    if document.is_repaired:
        return {"status": "skipped repaired input", "overlays": 0, "annotations": 0}
    overlays = remove_license_overlay(document)
    annotations = 0
    for page in document:
        for xref in [annotation.xref for annotation in page.annots()
                     if annotation.type[1] == "Watermark"]:
            page.delete_annot(page.load_annot(xref))
            annotations += 1
    return {"status": "checked", "overlays": overlays, "annotations": annotations}
