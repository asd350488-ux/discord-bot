# -*- coding: utf-8 -*-
"""Moon Bot v2｜獨立角色合照許願系統

本模組使用獨立 SQLite 資料庫，不讀寫 Moon Bot 原有資料表。
"""

import os
import re
import sqlite3
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from discord.ext import tasks
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import View, Button, Select

from config import BOT_ADMINS

# ==========================
# 🌙 基本設定
# ==========================

PHOTO_WISH_PANEL_CHANNEL_ID = 1567478569373007902
PHOTO_WISH_ANNOUNCEMENT_CHANNEL_ID = 1504815515795853432
PHOTO_WISH_ROLE_ID = 1504854895826698392
PHOTO_WISH_TIMEZONE = ZoneInfo("Asia/Taipei")
PHOTO_WISH_MOMMIES = ["小貓媽咪", "韓馨媽咪", "若曦璃媽咪"]

# 可透過環境變數指定 Render 持久磁碟路徑；未設定時存在本模組旁。
_DEFAULT_DB_PATH = Path(__file__).resolve().parent / "photo_wish.sqlite3"
DB_PATH = os.getenv("PHOTO_WISH_DB_PATH", str(_DEFAULT_DB_PATH))
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row
_db.execute("PRAGMA journal_mode=WAL")
_db.execute("""
CREATE TABLE IF NOT EXISTS photo_wish_tickets (
    channel_id TEXT PRIMARY KEY,
    guild_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    mommy_name TEXT NOT NULL,
    channel_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    closed_by TEXT,
    closed_at TEXT
)
""")
_db.execute("""
CREATE INDEX IF NOT EXISTS idx_photo_wish_user_status
ON photo_wish_tickets(user_id, status)
""")
_db.commit()

_create_lock = asyncio.Lock()

# 獨立排程紀錄，避免使用或修改 Moon Bot 原有 settings 資料。
_db.execute("""
CREATE TABLE IF NOT EXISTS photo_wish_schedule_log (
    action TEXT NOT NULL,
    run_date TEXT NOT NULL,
    PRIMARY KEY (action, run_date)
)
""")
_db.commit()


async def _get_text_channel(bot, channel_id: int):
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None
    return channel if isinstance(channel, discord.TextChannel) else None


async def _set_wish_channel_open(bot, is_open: bool):
    channel = await _get_text_channel(bot, PHOTO_WISH_PANEL_CHANNEL_ID)
    if channel is None:
        print("❌ 找不到新的角色許願面板／開放頻道")
        return False
    role = channel.guild.get_role(PHOTO_WISH_ROLE_ID)
    if role is None:
        try:
            role = await channel.guild.fetch_role(PHOTO_WISH_ROLE_ID)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            print("❌ 找不到角色許願身分組")
            return False
    overwrite = channel.overwrites_for(role)
    overwrite.view_channel = bool(is_open)
    try:
        await channel.set_permissions(role, overwrite=overwrite, reason="角色合照許願活動排程")
        return True
    except (discord.Forbidden, discord.HTTPException) as exc:
        print(f"❌ 更新角色許願頻道權限失敗：{exc}")
        return False


@tasks.loop(minutes=1)
async def photo_wish_schedule_check():
    now = datetime.now(PHOTO_WISH_TIMEZONE)
    day, hour, minute = now.day, now.hour, now.minute
    today = now.strftime("%Y-%m-%d")

    # 每月 2、16 日 00:00 開放新面板頻道。公告仍發在原公告頻道。
    if day in (2, 16) and hour == 0 and minute == 0:
        done = _db.execute("SELECT 1 FROM photo_wish_schedule_log WHERE action='open' AND run_date=?", (today,)).fetchone()
        if not done:
            opened = await _set_wish_channel_open(bot_instance, True)
            announcement = await _get_text_channel(bot_instance, PHOTO_WISH_ANNOUNCEMENT_CHANNEL_ID)
            if opened:
                if announcement:
                    await announcement.send(
                        "<@&1504854895826698392>\n\n"
                        "🌸 **角色合照許願活動開始！**\n\n"
                        "✨ **活動規則**\n\n"
                        "・每月僅 **2 日、16 日** 開放許願。\n"
                        "・每人每次僅能許願 **1 隻角色** 的合照。\n"
                        "・每位角色皆會提供 **2 張合照**。\n"
                        "・請耐心等待製作完成。\n"
                        "・其餘許願規則請至活動置頂文章觀看。\n\n"
                        "📢 **活動異動公告**\n"
                        "自 11 月起，因星弦媽咪個人因素及近期事務繁忙，旗下角色的許願活動將暫時停止開放。\n"
                        "未來若恢復開放，屆時會再另行公告。\n\n"
                        "⏰ **本次活動將於隔日 00:00 關閉許願區。**"
                    )
                _db.execute("INSERT OR IGNORE INTO photo_wish_schedule_log(action, run_date) VALUES('open', ?)", (today,))
                _db.commit()

    # 每月 2、16 日 23:30 結束提醒。
    if day in (2, 16) and hour == 23 and minute == 30:
        done = _db.execute("SELECT 1 FROM photo_wish_schedule_log WHERE action='notice' AND run_date=?", (today,)).fetchone()
        if not done:
            announcement = await _get_text_channel(bot_instance, PHOTO_WISH_ANNOUNCEMENT_CHANNEL_ID)
            if announcement:
                await announcement.send(
                    "⏰ **角色合照許願活動即將結束！**\n\n"
                    "<@&1504854895826698392>\n\n"
                    "距離本次角色合照許願活動結束還有 **30 分鐘**。\n\n"
                    "✨ **尚未許願的成員請把握最後機會！**\n\n"
                    "🔒 角色合照許願區將於今日 **00:00** 準時關閉。"
                )
                _db.execute("INSERT OR IGNORE INTO photo_wish_schedule_log(action, run_date) VALUES('notice', ?)", (today,))
                _db.commit()

    # 每月 3、17 日 00:00 關閉新面板頻道。
    if day in (3, 17) and hour == 0 and minute == 0:
        done = _db.execute("SELECT 1 FROM photo_wish_schedule_log WHERE action='close' AND run_date=?", (today,)).fetchone()
        if not done and await _set_wish_channel_open(bot_instance, False):
            _db.execute("INSERT OR IGNORE INTO photo_wish_schedule_log(action, run_date) VALUES('close', ?)", (today,))
            _db.commit()


@photo_wish_schedule_check.before_loop
async def before_photo_wish_schedule_check():
    await bot_instance.wait_until_ready()

bot_instance = None

# ==========================
# 📝 面板公告文字
# ==========================

PANEL_TEXT = r'''# <a:emoji_16:1506410360335372299> 每月2號&16號開放角色合照許願活動<a:emoji_16:1506410360335372299>

<a:9037arrowpink:1513841407562088629> 許願條件：

<a:962876purplehangingstars:1513841582795657307> C台：
與角色聊天達15等可許願角色合照
<a:962876purplehangingstars:1513841582795657307> T台：
與角色聊天達2等可許願角色合照
-# 留言處請附上「與角色聊天等級截圖」<a:246789whitehearts:1513832647137165322>

<a:emoji_6:1506068551075889322> 請麻煩一人限開一則串文，請勿重複開帖。

<a:emoji_6:1506068565470740560> 請註明清楚並寫明想要與哪位角色合照。
-# <a:37A4D13D1D944D97A42CC47334B10126:1515487828870430801> 僅星弦、韓馨、小貓、曦璃 媽咪們的崽崽<a:37A4D13D1D944D97A42CC47334B10126:1515487828870430801>

<a:emoji_7:1506068578632335542> 請提供你的「人設圖」。
-# （必須附圖片，人設圖請勿太過裸露，無圖將無法進行合照捏圖製作。若無人設圖，可先至 <#1504819731100602508> 許願人設圖。）
# <:4234_check_no:1513840902144262214> 請勿使用他人人設或是他人創作之角色圖

<a:emoji_8:1506068595220938862> 可補充合照需求細節，我們會盡可能滿足需求。
但 AI有時會混亂，請保留些彈性空間。

-# <a:141:1500695960328736931> 請勿要求太色情的動作，會被擋。

<a:emoji_9:1506068620000628956> 我們會依順序製作，請勿催件，請耐心等候與體諒。

-# <:19165kawaiicaution:1513841536964759654> 一次限一位角色參與，每人每次僅限提交一位角色參與合照。
# <a:89145theloveplanet:1513841261348524198> 媽咪們會在下一次開放日前完成並交付合照圖，合照圖共兩張。

-# <:19165kawaiicaution:1513841536964759654> 請勿竊取他人圖文設定，禁止盜用、截圖轉用、冒用他人角色圖與設定內容。
-# <:19165kawaiicaution:1513841536964759654> 請尊重每一份創作與角色心血。

# 自 115年 11 月起，因星弦媽咪個人因素及近期事務繁忙，旗下角色的許願活動將暫時停止開放。未來若恢復開放，屆時會再另行公告。'''

TICKET_INSTRUCTIONS = (
    "請依照以下格式填寫：\n\n"
    "老公：XXX\n"
    "服裝：XXX\n"
    "場景：XXX\n"
    "動作：XXX\n\n"
    "（並附上角色等級截圖&自己的人設圖）"
)


def _is_admin(user_id: int) -> bool:
    return int(user_id) in BOT_ADMINS


def _split_discord_message(text: str, limit: int = 1900):
    """依段落拆訊息，避免超過 Discord 2000 字限制。"""
    chunks = []
    current = ""
    for line in text.split("\n"):
        candidate = line if not current else current + "\n" + line
        if len(candidate) > limit and current:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _safe_channel_name(mommy_name: str, display_name: str) -> str:
    raw = f"{mommy_name}-{display_name}"
    raw = re.sub(r'[\\/:#@`*?"<>|]', "", raw)
    raw = re.sub(r"\s+", "-", raw).strip("- ")
    return raw[:95] or "角色合照許願"


class PhotoWishPanelView(View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="💕 點擊許願",
        style=discord.ButtonStyle.primary,
        custom_id="photo_wish:open_select",
    )
    async def open_select(self, interaction: discord.Interaction, button: Button):
        if interaction.guild is None:
            await interaction.response.send_message("請在伺服器內使用此功能。", ephemeral=True)
            return
        await interaction.response.send_message(
            "🌸 請選擇想許願的媽咪：",
            view=PhotoWishMommySelectView(),
            ephemeral=True,
        )


class PhotoWishMommySelectView(View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(PhotoWishMommySelect())


class PhotoWishMommySelect(Select):
    def __init__(self):
        options = [
            discord.SelectOption(label=name, value=name, emoji="💕")
            for name in PHOTO_WISH_MOMMIES
        ]
        super().__init__(
            placeholder="選擇一位媽咪",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="photo_wish:select_mommy",
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("❌ 無法確認伺服器成員資料。", ephemeral=True)
            return

        mommy_name = self.values[0]
        if mommy_name not in PHOTO_WISH_MOMMIES:
            await interaction.response.send_message("❌ 無效的媽咪選項。", ephemeral=True)
            return

        async with _create_lock:
            existing = _db.execute(
                "SELECT channel_id FROM photo_wish_tickets WHERE guild_id=? AND user_id=? AND status='open'",
                (str(interaction.guild.id), str(interaction.user.id)),
            ).fetchone()
            if existing:
                channel = interaction.guild.get_channel(int(existing["channel_id"]))
                if channel:
                    await interaction.response.send_message(
                        f"⚠️ 你已經有一個尚未完成的許願頻道：{channel.mention}\n請先等待管理員處理。",
                        ephemeral=True,
                    )
                    return
                _db.execute(
                    "UPDATE photo_wish_tickets SET status='deleted' WHERE channel_id=?",
                    (existing["channel_id"],),
                )
                _db.commit()

            await interaction.response.defer(ephemeral=True, thinking=True)
            guild = interaction.guild
            panel_channel = guild.get_channel(PHOTO_WISH_PANEL_CHANNEL_ID)
            category = panel_channel.category if isinstance(panel_channel, discord.TextChannel) else None

            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                interaction.user: discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    attach_files=True,
                    embed_links=True,
                    read_message_history=True,
                ),
            }

            bot_member = guild.me
            if bot_member is not None:
                overwrites[bot_member] = discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    manage_channels=True,
                    manage_messages=True,
                    read_message_history=True,
                    attach_files=True,
                    embed_links=True,
                )

            for admin_id in BOT_ADMINS:
                admin_member = guild.get_member(int(admin_id))
                if admin_member is None:
                    try:
                        admin_member = await guild.fetch_member(int(admin_id))
                    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                        continue
                overwrites[admin_member] = discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    manage_channels=True,
                    manage_messages=True,
                    read_message_history=True,
                    attach_files=True,
                    embed_links=True,
                )

            channel_name = _safe_channel_name(mommy_name, interaction.user.display_name)
            try:
                ticket_channel = await guild.create_text_channel(
                    name=channel_name,
                    category=category,
                    overwrites=overwrites,
                    topic=(
                        f"PhotoWish=1; User={interaction.user.id}; "
                        f"Mommy={mommy_name}; Status=Open"
                    ),
                    reason=f"角色合照許願：{interaction.user} 選擇 {mommy_name}",
                )
            except discord.Forbidden:
                await interaction.followup.send(
                    "❌ 機器人沒有建立頻道或設定頻道權限的權限，請通知管理員。",
                    ephemeral=True,
                )
                return
            except discord.HTTPException as exc:
                await interaction.followup.send(f"❌ 建立許願頻道失敗：{exc}", ephemeral=True)
                return

            _db.execute(
                "INSERT INTO photo_wish_tickets "
                "(channel_id, guild_id, user_id, mommy_name, channel_name, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'open', ?)",
                (
                    str(ticket_channel.id),
                    str(guild.id),
                    str(interaction.user.id),
                    mommy_name,
                    channel_name,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            _db.commit()

            await ticket_channel.send(
                content=f"{interaction.user.mention}\n\n{TICKET_INSTRUCTIONS}",
                view=PhotoWishTicketView(),
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
            )
            await interaction.followup.send(
                f"✅ 已為你建立 {mommy_name} 的專屬許願頻道：{ticket_channel.mention}\n"
                "請在頻道內填寫資料並附上角色等級截圖及自己的人設圖。",
                ephemeral=True,
            )


class PhotoWishTicketView(View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="🔒 管理員關閉許願頻道",
        style=discord.ButtonStyle.danger,
        custom_id="photo_wish:close_ticket",
    )
    async def close_ticket(self, interaction: discord.Interaction, button: Button):
        if not _is_admin(interaction.user.id):
            await interaction.response.send_message(
                "❌ 只有 BOT_ADMINS 設定中的管理員可以關閉許願頻道。",
                ephemeral=True,
            )
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("❌ 這不是有效的許願文字頻道。", ephemeral=True)
            return
        await interaction.response.send_message(
            "⚠️ 確定要關閉並刪除此許願頻道嗎？此操作無法復原。",
            view=PhotoWishConfirmCloseView(interaction.channel.id),
            ephemeral=True,
        )


class PhotoWishConfirmCloseView(View):
    def __init__(self, channel_id: int):
        super().__init__(timeout=60)
        self.channel_id = int(channel_id)

    @discord.ui.button(label="✅ 確認關閉", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: Button):
        if not _is_admin(interaction.user.id):
            await interaction.response.send_message("❌ 只有管理員可以關閉許願頻道。", ephemeral=True)
            return
        channel = interaction.guild.get_channel(self.channel_id) if interaction.guild else None
        if channel is None:
            await interaction.response.edit_message(content="⚠️ 頻道已不存在。", view=None)
            return
        await interaction.response.edit_message(content="🗑️ 正在關閉許願頻道……", view=None)
        try:
            await channel.delete(reason=f"角色合照許願由管理員 {interaction.user} 關閉")
            _db.execute(
                "UPDATE photo_wish_tickets SET status='closed', closed_by=?, closed_at=? WHERE channel_id=?",
                (
                    str(interaction.user.id),
                    datetime.now().isoformat(timespec="seconds"),
                    str(self.channel_id),
                ),
            )
            _db.commit()
        except discord.Forbidden:
            await interaction.followup.send("❌ 機器人沒有刪除頻道的權限。", ephemeral=True)
        except discord.HTTPException as exc:
            await interaction.followup.send(f"❌ 關閉頻道失敗：{exc}", ephemeral=True)

    @discord.ui.button(label="取消", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: Button):
        await interaction.response.edit_message(content="✅ 已取消關閉。", view=None)


def setup_photo_wish(bot: commands.Bot):
    """將本系統註冊至既有 Bot；不覆蓋既有事件或資料庫。"""
    global bot_instance
    if getattr(bot, "_photo_wish_setup", False):
        return
    bot_instance = bot
    if not photo_wish_schedule_check.is_running():
        photo_wish_schedule_check.start()

    bot.add_view(PhotoWishPanelView())
    bot.add_view(PhotoWishMommySelectView())
    bot.add_view(PhotoWishTicketView())

    async def role_wish_panel(interaction: discord.Interaction):
        if not _is_admin(interaction.user.id):
            await interaction.response.send_message("❌ 只有管理員可以使用此指令。", ephemeral=True)
            return
        if interaction.guild is None:
            await interaction.response.send_message("❌ 請在伺服器內使用此指令。", ephemeral=True)
            return

        channel = bot.get_channel(PHOTO_WISH_PANEL_CHANNEL_ID)
        if channel is None:
            try:
                channel = await bot.fetch_channel(PHOTO_WISH_PANEL_CHANNEL_ID)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = None
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "❌ 找不到角色許願面板頻道，請確認頻道 ID 與機器人權限。",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        chunks = _split_discord_message(PANEL_TEXT)
        try:
            for index, chunk in enumerate(chunks):
                if index == len(chunks) - 1:
                    await channel.send(chunk, view=PhotoWishPanelView())
                else:
                    await channel.send(chunk)
        except discord.Forbidden:
            await interaction.followup.send("❌ 機器人沒有在面板頻道發送訊息的權限。", ephemeral=True)
            return
        except discord.HTTPException as exc:
            await interaction.followup.send(f"❌ 發送面板失敗：{exc}", ephemeral=True)
            return
        await interaction.followup.send(
            f"✅ 角色合照許願面板已發布至 {channel.mention}。",
            ephemeral=True,
        )

    command = app_commands.Command(
        name="角色許願面板",
        description="在指定頻道發布角色合照許願面板",
        callback=role_wish_panel,
    )
    bot.tree.add_command(command)
    bot._photo_wish_setup = True
