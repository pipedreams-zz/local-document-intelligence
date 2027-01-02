"""Explizite öffentliche Navigation; keine Ableitung aus Forwarded-Headern."""

from html import escape
from pathlib import Path
from urllib.parse import urlsplit


def browser_hosts(cfg):
    return (
        [urlsplit(cfg.public_origin).hostname] if cfg.public_origin else ["localhost", "127.0.0.1"]
    )


def page_html(cfg, filename):
    html = Path(__file__).with_name(filename).read_text()
    pages = [
        ("review_ui.html", "Dokumentprüfung", "http://127.0.0.1:8092/"),
        ("knowledge_ui.html", "Dokumente befragen", "http://127.0.0.1:8092/ask"),
        ("taxonomy_ui.html", "Taxonomie", "http://127.0.0.1:8092/taxonomy"),
        ("admin_ui.html", "Administration", "http://127.0.0.1:8093/"),
        ("ocr_ui.html", "OCR-Labor", "http://127.0.0.1:8091/"),
    ]
    if "__LDI_NAVIGATION__" in html:
        title = next(label for name, label, _ in pages if name == filename)
        links = "".join(
            f'<a href="{url}"'
            + (' aria-current="page"' if name == filename else "")
            + f">{escape(label)}</a>"
            for name, label, url in pages
        )
        actions = ""
        if filename == "review_ui.html":
            actions = '<div class="page-actions" aria-label="Dokumentaktionen"><button id="sidebar-toggle" type="button" aria-controls="document-sidebar" aria-expanded="true">Dokumentliste ausblenden</button><button id="refresh" type="button">Aktualisieren</button></div>'
        elif filename == "admin_ui.html":
            actions = '<div class="page-actions"><nav class="section-navigation" aria-label="Administrationsbereiche"><a href="#main">Betrieb</a><a href="#inbox">Inbox</a><a href="#ocr-profiles">OCR-Pipeline</a><a href="#backups">Sicherungen</a><a href="#updates">Updates</a><a href="#model-lab">Modellvergleich &amp; Rückmeldungen</a></nav><button id="refresh" type="button">Aktualisieren</button></div>'
        navigation = Path(__file__).with_name("navigation.html").read_text()
        navigation = (
            navigation.replace("__PAGE_TITLE__", escape(title))
            .replace("__PAGE_LINKS__", links)
            .replace("__PAGE_ACTIONS__", actions)
        )
        html = html.replace("__LDI_NAVIGATION__", navigation)
    if cfg.public_origin:
        for port, path in ((8091, "/ocr"), (8092, "/"), (8093, "/admin")):
            html = html.replace(f"http://127.0.0.1:{port}/", path)
    link = ""
    if cfg.paperless_enabled:
        url = cfg.paperless_browser_base or cfg.paperless_base
        link = (
            f'<a class="paperless-home" href="{escape(url.rstrip("/"))}/" '
            'target="_blank" rel="noopener noreferrer" aria-label="Paperless in neuem Tab öffnen">Paperless ↗</a>'
        )
    return html.replace("__PAPERLESS_LINK__", link)


def asset_js(cfg, filename):
    script = Path(__file__).with_name(filename).read_text()
    return script.replace("/backend/", "/admin-backend/") if cfg.public_origin else script
