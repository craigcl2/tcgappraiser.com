"""The public glossary page, built from the same list the chat answers from."""
import re
from html import escape
from pathlib import Path

from collection_agent.tools.glossary import TERMS, pictures


def _title(term: str) -> str:
    return term if term.startswith("ex,") else term[0].upper() + term[1:]


def _figure(p: dict) -> str:
    return (f'<figure><a href="{escape(p["url"])}" target="_blank" rel="noopener">'
            f'<img src="{escape(p["image"])}" alt="{escape(p["name"])}" loading="lazy" onerror="gone(this)"></a>'
            f'<figcaption><b>{escape(p["name"])}</b><br>{escape(p["note"])}</figcaption></figure>')


def page(template: Path) -> str:
    links, sections = [], []
    for term, _, meaning in sorted(TERMS, key=lambda t: t[0].lower()):
        slug, title = re.sub(r"[^a-z0-9]+", "-", term.lower()), escape(_title(term))
        shown = "".join(map(_figure, pictures(term)))
        links.append(f'<a href="#{slug}">{title}</a>')
        sections.append(f'<section id="{slug}"><h2>{title}</h2><p>{escape(meaning.replace("Pokemon", "Pokémon"))}</p>'
                        + (f'<div class="pics">{shown}</div>' if shown else "") + "</section>")
    html = template.read_text(encoding="utf-8")
    return html.replace("<!--LINKS-->", "\n".join(links)).replace("<!--TERMS-->", "\n".join(sections))
