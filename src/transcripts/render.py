from base64 import b64encode
from datetime import datetime
from functools import cache
from html import escape
from pathlib import Path

from src.database.models import Ticket

from .content import body, text
from .icons import LICENSE, icon
from .media import CDN
from .messages import Entry
from .people import Person
from .timeline import action_row, timeline

ASSETS = Path(__file__).parent / "assets"


@cache
def stylesheet() -> str:
    css = (ASSETS / "chat.css").read_text()
    for name in ("latin", "cyrillic"):
        encoded = b64encode((ASSETS / f"{name}.woff2").read_bytes()).decode("ascii")
        css = css.replace(f"@{name}@", encoded)
    return css + "\n/*" + (ASSETS / "OFL.txt").read_text() + "*/"


def date(value: datetime) -> str:
    return value.strftime("%d %b %Y · %H:%M")


def person_styles(people: dict[int, Person]) -> str:
    rules = []
    for uid, person in people.items():
        if person.avatar:
            rules.append(
                f".u{uid} .avatar{{background-image:url(data:image/png;base64,{person.avatar});color:transparent}}"
            )
        if person.color:
            rules.append(f".u{uid} b{{color:{person.color}}}")
    return "".join(rules)


def message(
    entry: Entry,
    entries: dict[int, Entry],
    people: dict[int, Person],
    media: dict[str, str],
) -> str:
    person = people.get(entry.author, Person("Unknown user"))
    name = escape(person.name)
    reply = ""
    parent = entries.get(entry.data.get("replied_to"))
    if parent:
        original = people.get(parent.author, Person("Unknown user"))
        preview = text((parent.data.get("content") or "Message")[:100], people)
        reply = f'<a class="reply" href="#m{parent.id}">{icon("reply")} @{escape(original.name)} &nbsp; {preview}</a>'
    tag = '<span class="bot">APP</span>' if person.bot else ""
    history = ""
    if entry.versions:
        previous = "".join(
            f"<section><small>Before {date(at)}</small>{body(version, people, media)}</section>"
            for at, version in entry.versions
        )
        history = f"<details><summary>Edit history ({len(entry.versions)})</summary>{previous}</details>"
    deleted = (
        f'<span class="deleted">Deleted · {date(entry.deleted)}</span>'
        if entry.deleted
        else ""
    )
    return f"""<article id="m{entry.id}" class="u{entry.author}">
    {reply}<div class="avatar">{escape(person.name[:1].upper())}</div>
    <b title="{entry.author or ""}">{name}</b>{tag}<time>{entry.created:%H:%M}</time>{deleted}
    {body(entry.data, people, media)}{history}</article>"""


def render(
    ticket: Ticket,
    guild: str,
    entries: dict[int, Entry],
    people: dict[int, Person],
    media: dict[str, str] | None = None,
) -> bytes:
    def by(uid):
        if not uid:
            return "Unassigned"
        return f'<span title="{uid}">{escape(people[uid].name)}</span>'

    hosts = " ".join("https://" + host for host in sorted(CDN))
    rows = []
    day = None
    for at, entry in timeline(entries, ticket.activities):
        if day != at.date():
            day = at.date()
            rows.append(f'<div class="day">{day:%B %d, %Y}</div>')
        if isinstance(entry, Entry):
            rows.append(message(entry, entries, people, media or {}))
        else:
            rows.append(action_row(entry, people))
    title = escape(ticket.title or "Support ticket")
    description = text(ticket.description or "", people)
    status = "Reviewing" if ticket.moderator_id else "Open"
    closer = closed = ""
    if ticket.closed_at:
        status = f'{icon("lock-keyhole")} Closed'
        closer = f"<div>Closed by{by(ticket.closed_by_id)}</div>"
        closed = f" &nbsp; · &nbsp; Closed {date(ticket.closed_at)}"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data: {hosts}; media-src data: {hosts}; base-uri 'none'">
<title>Ticket #{ticket.short_id} · {title}</title>
<style>/*{LICENSE}*/{stylesheet()}{person_styles(people)}</style></head><body>
<header><nav><strong>#</strong> ticket-{ticket.short_id}<em>{escape(guild)}</em>
<span class="status">{status}</span></nav></header>
<main><h1>{title}</h1><p>{description}</p>
<div class="meta"><div>Opened by{by(ticket.author_id)}</div>
<div>Accepted by{by(ticket.moderator_id)}</div>{closer}</div>
<div class="dates">Opened {date(ticket.created_at)}{closed} &nbsp; · &nbsp; UTC</div>
{"".join(rows) or "<aside>No messages recorded.</aside>"}
<footer>Tikit &nbsp; · &nbsp; {len(entries)} messages &nbsp; · &nbsp; All times UTC</footer>
</main></body></html>""".encode()
