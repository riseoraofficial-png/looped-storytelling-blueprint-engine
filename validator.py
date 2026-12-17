#!/usr/bin/env python3
import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr"
}
INPUT_NO_LABEL_TYPES = {"hidden", "submit", "button", "reset"}
LANDMARKS = ("header", "nav", "main", "footer")


class Audit(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.errors = []
        self.ids = []
        self.id_order = []
        self.headings = []
        self.sections = []
        self.imgs_no_alt = []
        self.inputs = []
        self.labels_for = []
        self.tags_seen = set()
        self.has_html = False
        self.html_lang = None
        self.inline_style = False

    def _record(self, tag, attrs, push):
        a = dict(attrs)
        self.tags_seen.add(tag)

        if tag == "html":
            self.has_html = True
            self.html_lang = a.get("lang")

        if "id" in a and a.get("id") not in (None, ""):
            self.ids.append(a["id"])
            self.id_order.append(a["id"])

        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))

        if tag == "section":
            self.sections.append(a.get("id", ""))

        if tag == "img" and not (a.get("alt") or "").strip():
            self.imgs_no_alt.append(a.get("src", "?"))

        if tag == "input":
            t = (a.get("type") or "text").lower()
            if t not in INPUT_NO_LABEL_TYPES:
                self.inputs.append(a.get("id", ""))

        if tag == "label" and a.get("for"):
            self.labels_for.append(a.get("for"))

        if "style" in a:
            self.inline_style = True

        if push and tag not in VOID:
            self.stack.append(tag)

    def handle_starttag(self, tag, attrs):
        self._record(tag, attrs, push=True)

    def handle_startendtag(self, tag, attrs):
        self._record(tag, attrs, push=False)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}> with empty stack")
            return
        if self.stack[-1] == tag:
            self.stack.pop()
        else:
            self.errors.append(f"mismatch: expected </{self.stack[-1]}>, got </{tag}>")
            if tag in self.stack:
                while self.stack and self.stack[-1] != tag:
                    self.stack.pop()
                if self.stack:
                    self.stack.pop()


def validate(html_path: Path, state_path: Path):
    p = Audit()
    src = html_path.read_text(encoding="utf-8", errors="replace")
    p.feed(src)
    p.close()

    issues = list(p.errors)

    if p.stack:
        issues.append(f"unclosed tags at EOF: {p.stack}")

    if not p.has_html:
        issues.append("missing <html> element")
    elif not (p.html_lang and p.html_lang.strip()):
        issues.append("html element missing lang attribute")

    for lm in LANDMARKS:
        if lm not in p.tags_seen:
            issues.append(f"missing landmark <{lm}>")

    if not p.headings:
        issues.append("no headings found")
    else:
        if p.headings.count(1) != 1:
            issues.append(f"expected exactly one <h1>, found {p.headings.count(1)}")
        for i in range(len(p.headings) - 1):
            if p.headings[i + 1] - p.headings[i] > 1:
                issues.append(f"heading skip h{p.headings[i]} -> h{p.headings[i + 1]}")

    dupes = sorted({i for i in p.ids if p.ids.count(i) > 1})
    if dupes:
        issues.append(f"duplicate ids: {dupes}")

    if p.imgs_no_alt:
        issues.append(f"img without alt: {p.imgs_no_alt}")

    labels_set = set(p.labels_for)
    orphans = [i for i in p.inputs if (not i) or (i not in labels_set)]
    if orphans:
        issues.append(f"input without matching <label for>: {orphans}")

    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception as e:
            issues.append(f"state file unreadable: {e}")

    if state:
        req = state.get("required_section_ids", [])
        present = []
        for sid in req:
            if sid not in p.id_order:
                issues.append(f"missing required section id={sid}")
            else:
                present.append((sid, p.id_order.index(sid)))

        idxs = [pos for _, pos in present]
        if idxs != sorted(idxs):
            issues.append("required section ids out of order")

        phase = str(state.get("phase", ""))
        if phase.startswith("Phase 1"):
            if "script" in p.tags_seen:
                issues.append("script tag not allowed in Phase 1")
            if "style" in p.tags_seen:
                issues.append("style tag not allowed in Phase 1")
            if p.inline_style:
                issues.append("inline style attribute not allowed in Phase 1")

    return {
        "file": str(html_path),
        "exit_code": 1 if issues else 0,
        "issues": issues,
        "sections_found": p.sections,
        "headings": p.headings,
        "ids": p.id_order,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("html", nargs="?", default="index.html")
    ap.add_argument("--state", default="project_state.json")
    args = ap.parse_args()

    html_path = Path(args.html)
    state_path = Path(args.state)

    if not html_path.exists():
        print(json.dumps({
            "file": str(html_path),
            "exit_code": 1,
            "issues": [f"{html_path} not found"]
        }, indent=2))
        return 1

    out = validate(html_path, state_path)
    print(json.dumps(out, indent=2))
    return out["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
