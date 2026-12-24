"""Format Discord replies without widening their audience."""
import discord

NO_MENTIONS = discord.AllowedMentions.none()
BLUE = 0x568DFC
WARNING = 0xF5B86B
FOOTER = "Evanescent • evanescent.cool"
TITLES = {
    "link": "Discord connection",
    "storage": "Your Media storage",
    "host-storage": "Media storage overview",
    "host-invite": "Media invite",
    "host-account": "Media account action",
    "host-confirm": "Confirm Media action",
    "blog-channel": "Blog announcements",
    "ping": "Bot latency",
    "my-ping": "Bot latency",
    "uptime": "Bot uptime",
    "userinfo": "Discord profile",
    "serverinfo": "Server overview",
    "help": "Evanescent commands",
}


def reply_embed(interaction, message, *, title=None, warning=False, image=None, thumbnail=None):
    command = getattr(interaction, "command", None)
    name = getattr(command, "name", "")
    title = title or TITLES.get(name) or name.replace("-", " ").capitalize() or "Evanescent"
    embed = discord.Embed(title=title[:256], description=message[:3800],
                          colour=WARNING if warning else BLUE)
    embed.set_footer(text=FOOTER)
    if image:
        embed.set_image(url=image)
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    return embed


async def send_reply(interaction, message, *, private=True, title=None, warning=False,
                     image=None, thumbnail=None, **options):
    method = (interaction.followup.send if interaction.response.is_done()
              else interaction.response.send_message)
    # Channel-level Embed Links is not needed to attempt a private interaction reply.
    # Public helpers can still answer in a channel where embeds aren't permitted.
    if not private and not interaction.app_permissions.embed_links:
        fallback = f"{message}\n{image}" if image else message
        await method(fallback[:1900], ephemeral=False,
                     allowed_mentions=NO_MENTIONS, **options)
        return
    embed = reply_embed(interaction, message, title=title, warning=warning,
                        image=image, thumbnail=thumbnail)
    await method(embed=embed, ephemeral=private, allowed_mentions=NO_MENTIONS, **options)
