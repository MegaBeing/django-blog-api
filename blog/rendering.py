"""
Turn a post's source (Markdown or legacy HTML) into clean, theme-neutral HTML.

The output keeps *structure only* (headings, paragraphs, lists, tables, images, links, quotes, code,
whitelisted video/map embeds). Colours, fonts, classes, inline styles, <style> and <script> are removed,
so every website can style posts with its own theme.

Markdown can reference assets of the post's website:  ![Alt text](asset:S-1771)  or  [see photo](asset:S-1771)
`S-1771` is the asset code (file name without extension); an asset id also works.
"""
import html as htmlmod
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

import markdown
import nh3
from django.utils.text import slugify

ALLOWED_TAGS = {
    "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6",
    "a", "img", "figure", "figcaption",
    "ul", "ol", "li", "dl", "dt", "dd",
    "blockquote", "pre", "code", "kbd", "samp",
    "em", "strong", "b", "i", "u", "s", "del", "ins", "sup", "sub", "mark", "small", "abbr", "cite", "q",
    "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption",
    "details", "summary", "iframe",
}
ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"src", "alt", "title", "width", "height"},
    "th": {"colspan", "rowspan", "scope"},
    "td": {"colspan", "rowspan"},
    "code": {"class"},
    "abbr": {"title"},
    "ol": {"start"},
    "iframe": {"src", "title", "allow", "allowfullscreen", "width", "height"},
    **{f"h{n}": {"id"} for n in range(1, 7)},
    "sup": {"id"},
    "li": {"id"},
}
EMBED_HOSTS = re.compile(
    r"^https://(www\.)?(youtube\.com/embed/|youtube-nocookie\.com/embed/|player\.vimeo\.com/video/|google\.com/maps/embed)",
    re.I,
)
ASSET_REF = re.compile(r"\]\(\s*asset:([^)\s]+)\s*(\"[^\"]*\")?\s*\)")
WORDS_PER_MINUTE = 200


@dataclass
class Rendered:
    html: str = ""
    toc: list = field(default_factory=list)  # [{"id", "text", "level"}]
    reading_minutes: int = 0
    excerpt: str = ""
    missing_assets: list = field(default_factory=list)


def _attribute_filter(element, attribute, value):
    if element == "iframe" and attribute == "src":
        return value if EMBED_HOSTS.match(value or "") else None
    if element == "code" and attribute == "class":
        langs = [c for c in (value or "").split() if re.fullmatch(r"language-[\w+#-]+", c)]
        return " ".join(langs) or None
    return value


def sanitize(raw_html: str) -> str:
    cleaned = nh3.clean(
        raw_html or "",
        tags=ALLOWED_TAGS,
        clean_content_tags={"script", "style", "noscript", "template", "object", "embed", "svg", "math"},
        attributes=ALLOWED_ATTRIBUTES,
        attribute_filter=_attribute_filter,
        url_schemes={"http", "https", "mailto", "tel"},
        link_rel="noopener noreferrer",
        set_tag_attribute_values={"img": {"loading": "lazy", "decoding": "async"}, "iframe": {"loading": "lazy"}},
    )
    # Iframes whose src was rejected are useless shells: drop them.
    return re.sub(r"<iframe(?![^>]*\bsrc=)[^>]*>\s*</iframe>", "", cleaned)


def resolve_assets(text: str, website):
    """Replace `(asset:CODE)` link targets with the asset's public URL. Returns (text, missing_codes)."""
    from assets.models import Asset

    missing = []
    cache = {}

    def lookup(ref):
        if ref in cache:
            return cache[ref]
        qs = Asset.objects.filter(website=website) if website else Asset.objects.none()
        asset = None
        if re.fullmatch(r"[0-9a-f]{24}", ref):
            asset = qs.filter(pk=ref).first()
        if asset is None:
            # Code = file name without extension (case-insensitive), newest first.
            for a in qs.filter(original_name__istartswith=ref).order_by("-created_at")[:20]:
                stem = a.original_name.rsplit(".", 1)[0] if "." in a.original_name else a.original_name
                if stem.lower() == ref.lower():
                    asset = a
                    break
        cache[ref] = asset.file.url if asset and asset.file else None
        return cache[ref]

    def sub(m):
        ref, title = m.group(1), m.group(2) or ""
        url = lookup(ref)
        if url is None:
            missing.append(ref)
            return m.group(0)
        return f"]({url}{' ' + title if title else ''})"

    return ASSET_REF.sub(sub, text or ""), sorted(set(missing))


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def _text(fragment: str) -> str:
    p = _Text()
    p.feed(fragment)
    return re.sub(r"\s+", " ", "".join(p.parts)).strip()


def _add_heading_ids(html: str):
    """Give h2–h4 stable ids (keeping existing ones) and build a TOC."""
    toc, used = [], set()

    def sub(m):
        level, attrs, inner = m.group(1), m.group(2) or "", m.group(3)
        text = _text(inner)
        existing = re.search(r'\bid="([^"]+)"', attrs)
        hid = existing.group(1) if existing else (slugify(text)[:60] or f"section-{len(toc) + 1}")
        base, n = hid, 2
        while hid in used:
            hid, n = f"{base}-{n}", n + 1
        used.add(hid)
        if level in "234":
            toc.append({"id": hid, "text": text, "level": int(level)})
        return f'<h{level} id="{htmlmod.escape(hid, quote=True)}">{inner}</h{level}>'

    html = re.sub(r"<h([1-6])(\s[^>]*)?>(.*?)</h\1>", sub, html, flags=re.S | re.I)
    return html, toc


def render(source: str, fmt: str = "markdown", website=None) -> Rendered:
    out = Rendered()
    if fmt == "markdown":
        text, out.missing_assets = resolve_assets(source, website)
        raw = markdown.markdown(text, extensions=["extra", "sane_lists", "toc"], output_format="html")
    else:
        raw = source or ""
    html, out.toc = _add_heading_ids(sanitize(raw))
    out.html = html
    words = len(_text(html).split())
    out.reading_minutes = max(1, round(words / WORDS_PER_MINUTE)) if words else 0
    first_p = re.search(r"<p>(.*?)</p>", html, re.S)
    if first_p:
        t = _text(first_p.group(1))
        out.excerpt = t if len(t) <= 200 else t[:197].rsplit(" ", 1)[0] + "…"
    return out


def render_post(post) -> Rendered:
    fmt = getattr(post, "format", "markdown") or "markdown"
    source = post.body if fmt == "markdown" else post.content
    return render(source, fmt, post.website if post.website_id else None)
