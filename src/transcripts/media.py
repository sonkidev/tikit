import asyncio
import mimetypes
from base64 import b64encode
from collections import Counter
from html import escape
from urllib.parse import urlsplit

import aiohttp

from .messages import Entry

CDN = {
    "cdn.discordapp.com",
    "media.discordapp.net",
    "images-ext-1.discordapp.net",
    "images-ext-2.discordapp.net",
}
TYPES = {
    "image/png",
    "image/apng",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "image/avif",
    "video/mp4",
    "video/webm",
    "video/ogg",
    "video/quicktime",
    "audio/mpeg",
    "audio/mp4",
    "audio/ogg",
    "audio/wav",
    "audio/webm",
    "audio/flac",
}


def source(item: dict) -> str:
    for field in ("url", "proxy_url"):
        url = item.get(field) or ""
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme == "https" and parsed.netloc in CDN:
            return url
    return ""


def mime(item: dict) -> str:
    kind = (item.get("content_type") or "").split(";")[0].lower()
    if kind in TYPES:
        return kind
    path = item.get("filename") or urlsplit(source(item)).path
    return mimetypes.guess_type(path)[0] or ""


def items(data: dict):
    yield from data.get("attachments", [])
    yield from data.get("sticker_items", [])
    for embed in data.get("embeds", []):
        for field in ("video", "image", "thumbnail"):
            if embed.get(field):
                yield embed[field]


async def download(session: aiohttp.ClientSession, url: str, limit: int) -> str:
    async with session.get(url, allow_redirects=False) as response:
        if response.status != 200 or response.content_type not in TYPES:
            return ""
        if (response.content_length or 0) > limit:
            return ""
        data = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            data.extend(chunk)
            if len(data) > limit:
                return ""
        if not data:
            return ""
        return f"data:{response.content_type};base64," + b64encode(data).decode("ascii")


async def inline_media(entries: dict[int, Entry], budget: int) -> dict[str, str]:
    # The same attachment can occur in several revisions of a message.
    counts = Counter(
        url
        for entry in entries.values()
        for state in [entry.data, *(v for _, v in entry.versions)]
        for item in items(state)
        if (url := source(item))
    )
    result = {}
    if not counts or budget <= 0:
        return result
    timeout = aiohttp.ClientTimeout(total=6)
    async with aiohttp.ClientSession(
        timeout=timeout, cookie_jar=aiohttp.DummyCookieJar()
    ) as session:
        try:
            async with asyncio.timeout(25):
                for url, count in counts.items():
                    limit = (budget // count - 64) * 3 // 4
                    if limit <= 0:
                        continue
                    try:
                        uri = await download(session, url, limit)
                    except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
                        continue
                    if uri:
                        result[url] = uri
                        budget -= len(uri) * count
        except TimeoutError:
            pass
    return result


def preview(item: dict, media: dict[str, str]) -> str:
    url = source(item)
    if not url:
        return ""
    uri = media.get(url)
    kind = uri[5:].split(";", 1)[0] if uri else mime(item)
    if kind not in TYPES:
        return ""
    src = uri or escape(url)
    label = escape(
        item.get("description") or item.get("filename") or item.get("name") or "Media"
    )
    tag = kind.split("/")[0]
    if tag == "image":
        html = f'<img src="{src}" alt="{label}" loading="lazy">'
    else:
        html = (
            f'<{tag} controls preload="metadata" src="{src}" aria-label="{label}"></{tag}>'
        )
    if not uri:
        html += "<small>Online preview</small>"
    if (item.get("filename") or "").startswith("SPOILER_"):
        html = f"<details><summary>Show spoiler</summary>{html}</details>"
    return f'<div class="media">{html}</div>'
