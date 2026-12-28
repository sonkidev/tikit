import re
from html import escape
from urllib.parse import urlsplit

from .icons import icon
from .media import items, preview
from .people import Person


def text(value: str, people: dict[int, Person]) -> str:
    def mention(match):
        person = people.get(int(match[1]))
        return f"<mark>@{escape(person.name if person else match[1])}</mark>"

    safe = re.sub(r"&lt;@!?(\d{1,20})&gt;", mention, escape(value))
    safe = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", safe)
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", safe)


def components(items: list[dict]) -> list[str]:
    lines = []
    for item in items:
        if item.get("content"):
            lines.append(item["content"].lstrip("# "))
        if item.get("label"):
            lines.append(item["label"])
        lines.extend(components(item.get("components", [])))
    return lines


def attachment(item: dict) -> str:
    name = escape(item.get("filename") or "Attachment")
    url = item.get("url") or ""
    if urlsplit(url).scheme == "https":
        name = f'<a href="{escape(url)}" rel="noreferrer noopener">{name}</a>'
    return f'<div class="file">{icon("download")} {name}</div>'


def body(data: dict, people: dict[int, Person], media: dict[str, str]) -> str:
    blocks = []
    if data.get("content"):
        blocks.append(f"<p>{text(data['content'], people)}</p>")
    blocks.extend(html for item in items(data) if (html := preview(item, media)))
    for item in data.get("attachments", []):
        blocks.append(attachment(item))
    for embed in data.get("embeds", []):
        parts = [embed.get(k) for k in ("title", "description", "url")]
        parts += [f"{f['name']}: {f['value']}" for f in embed.get("fields", [])]
        if any(parts):
            blocks.append(
                "<aside>" + text("\n".join(filter(None, parts)), people) + "</aside>"
            )
    lines = components(data.get("components", []))
    if lines:
        blocks.append("<aside>" + text("\n".join(lines), people) + "</aside>")
    for item in data.get("sticker_items", []):
        blocks.append(f"<small>Sticker · {escape(item['name'])}</small>")
    if data.get("poll"):
        poll = data["poll"]
        lines = [poll.get("question", {}).get("text", "Poll")]
        lines += [a["poll_media"].get("text", "") for a in poll.get("answers", [])]
        blocks.append("<aside>" + text("\n".join(lines), people) + "</aside>")
    if data.get("pinned"):
        blocks.append("<small>Pinned</small>")
    if not blocks:
        notice = "Pinned a message" if data.get("type") == 6 else "Content unavailable"
        blocks.append(f"<small>{notice}</small>")
    return "".join(blocks)
