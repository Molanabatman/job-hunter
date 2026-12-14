"""Small text and time helpers shared by sources and the pipeline."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import unquote

_BLOCK_TAGS = {
    "p", "div", "br", "li", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "header", "footer", "blockquote", "pre", "table",
}
_SKIP_TAGS = {"script", "style", "noscript", "template"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)  # entities in text and attributes are decoded
        self.parts: list[str] = []
        self._skip = 0
        self._href: str | None = None
        self._anchor_start = 0
        self._li_marks: list[int] = []  # where each open list item's text starts

    def _block_break(self, tag: str) -> None:
        # Inside a list item, <p>/<div> must not split "- " from its text.
        inline = self._li_marks and tag not in ("ul", "ol")
        self.parts.append(" " if inline else "\n")

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag == "li":
            self.parts.append("\n- ")
            self._li_marks.append(len(self.parts))
        elif tag in _BLOCK_TAGS:
            self._block_break(tag)
        if tag == "a":
            self._href = (dict(attrs).get("href") or "").strip()
            self._anchor_start = len(self.parts)

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "li":
            if self._li_marks:
                mark = self._li_marks.pop()
                if not "".join(self.parts[mark:]).strip():
                    del self.parts[mark - 1:]  # an empty item: drop its bullet
        elif tag in _BLOCK_TAGS:
            self._block_break(tag)
        if tag == "a" and self._href is not None:
            # Keep a link's target when the visible text does not show it: posts hide
            # apply addresses in mailto: links and shorten long URLs in link text.
            href, self._href = self._href, None
            shown = "".join(self.parts[self._anchor_start:])
            target = None
            if href.lower().startswith("mailto:"):
                target = unquote(href[len("mailto:"):].split("?")[0]).strip()
            elif href.lower().startswith(("http://", "https://")):
                target = href
            if target and target not in shown:
                self.parts.append(f" ({target})")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(markup: str | None) -> str:
    """Plain text from HTML: block tags become line breaks, entities are decoded,
    mailto: addresses are kept, whitespace is tidied."""
    if not markup:
        return ""
    if "<" not in markup and "&" not in markup:
        text = markup
    else:
        parser = _TextExtractor()
        parser.feed(markup)
        parser.close()
        text = "".join(parser.parts)  # already decoded: do not unescape twice
    text = text.replace("\r\n", "\n").replace("\xa0", " ")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_time(value) -> datetime | None:
    """A UTC datetime from ISO 8601, RFC 2822 (RSS), or epoch seconds/milliseconds.
    None when the value is empty or unreadable."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
        number = float(value)
        if number > 1e12:  # milliseconds
            number /= 1000
        dt = datetime.fromtimestamp(number, tz=timezone.utc)
    elif isinstance(value, str):
        raw = value.strip()
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = parsedate_to_datetime(raw)
            except (TypeError, ValueError, IndexError):
                return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit]
