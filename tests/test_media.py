import unittest
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock, patch

from src.transcripts.content import body
from src.transcripts.media import download, inline_media, preview, source

URL = "https://cdn.discordapp.com/attachments/1/2/demo.png"


class MediaTests(unittest.IsolatedAsyncioTestCase):
    def test_inline_and_spoilers(self):
        for mime, tag in [
            ("image/gif", "img"),
            ("video/mp4", "video"),
            ("audio/ogg", "audio"),
        ]:
            uri = f"data:{mime};base64,AAAA"
            html = preview({"url": URL, "filename": "SPOILER_x"}, {URL: uri})
            self.assertIn(f"<{tag} ", html)
            self.assertIn(uri, html)
            self.assertIn("<details>", html)
            self.assertNotIn("autoplay", html)

    def test_proxy_and_untrusted_hosts(self):
        for url in (
            "http://cdn.discordapp.com/a.png",
            "https://cdn.discordapp.com.example.org/test.png",
            "https://localhost/x",
        ):
            self.assertFalse(source({"url": url}))
        item = {"url": "https://example.org/image", "proxy_url": URL}
        html = body({"embeds": [{"image": item}]}, {}, {})
        self.assertIn(f'<img src="{URL}"', html)
        self.assertIn("Online preview", html)
        self.assertNotIn("example.org", html)

    async def test_revisions_share_download_and_respect_size(self):
        data = {"attachments": [{"url": URL}]}
        entries = {1: Item(data=data, versions=[(None, data)])}
        with patch("src.transcripts.media.download", new_callable=AsyncMock) as fetch:
            fetch.return_value = "data:image/png;base64,AAAA"
            self.assertEqual(
                await inline_media(entries, 2048), {URL: fetch.return_value}
            )
            fetch.assert_awaited_once()
            self.assertLess(fetch.await_args.args[2], 1024)
            self.assertEqual(await inline_media(entries, 10), {})
            fetch.side_effect = TimeoutError
            self.assertEqual(await inline_media(entries, 2048), {})

    async def test_bounded_stream(self):
        from unittest.mock import MagicMock

        session = MagicMock()
        response = session.get.return_value.__aenter__.return_value
        response.status = 200
        response.content_type = "image/png"
        response.content_length = None
        response.content = MagicMock()
        response.content.iter_chunked.return_value.__aiter__.return_value = [
            b"abc",
            b"def",
        ]
        self.assertEqual(await download(session, URL, 5), "")
        session.get.assert_called_once_with(URL, allow_redirects=False)
        self.assertEqual(
            await download(session, URL, 6), "data:image/png;base64,YWJjZGVm"
        )
