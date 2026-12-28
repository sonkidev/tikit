import discord


def snapshot(message: discord.Message) -> dict:
    reference = message.reference
    return {
        "author_name": getattr(message.author, "display_name", None),
        "content": message.content,
        "attachments": [
            {
                "id": str(a.id),
                "filename": a.filename,
                "content_type": getattr(a, "content_type", None),
                "proxy_url": getattr(a, "proxy_url", None),
                "url": a.url,
                "size": a.size,
            }
            for a in message.attachments
        ],
        "embeds": [embed.to_dict() for embed in message.embeds],
        "components": [component.to_dict() for component in message.components],
        "sticker_items": [
            {"id": str(sticker.id), "name": sticker.name, "url": str(sticker.url)}
            for sticker in message.stickers
        ],
        "replied_to": reference.message_id if reference else None,
        "pinned": message.pinned,
        "flags": message.flags.value,
        "type": message.type.value,
    }


def edit_data(payload: discord.RawMessageUpdateEvent) -> dict:
    # An update can change just a preview or a pin. Preserve omitted fields.
    fields = (
        "content",
        "attachments",
        "embeds",
        "components",
        "pinned",
        "flags",
        "edited_timestamp",
        "sticker_items",
        "poll",
    )
    return {key: payload.data[key] for key in fields if key in payload.data}
