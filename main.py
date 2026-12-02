# -*- coding: utf-8 -*-
import discord
from moon_prize_lookup import setup_moon_prize_lookup
from systems.test_achievement_box_discord_ready_v2 import setup as setup_achievement_box_test
from systems.moon_achievement_ui_v2 import setup_achievement_redemption
from systems.moon_life import setup_moon_life
from systems.streak_lottery import setup_streak_lottery
from character_birthday import setup_character_birthday
from systems.limited_lottery import setup_limited_lottery
from systems.character_test import setup_character_test
from systems.mommy_roles import setup_mommy_roles
from systems.character_exam import setup_character_exam
from systems.bigsmall import setup_bigsmall
from systems.duel import setup_duel
from systems.photo_wish import setup_photo_wish
from systems.slot import setup_slot
from config import EXCLUDED_USERS
from discord import app_commands
from discord.ext import commands, tasks
from discord.ui import View, Button
import sqlite3
from datetime import datetime, timedelta, time
import pytz
import os
import threading
from http.server import SimpleHTTPRequestHandler
from socketserver import TCPServer
import random
import asyncio
from PIL import Image, ImageDraw, ImageFont
import aiohttp
import io
from events import CHECKIN_EVENTS, EVENT_THEMES
from config import *
from systems.welcome import create_welcome_card
from blessings import (
    CHECKIN_BLESSINGS,
    RARE_BLESSINGS,
    EPIC_BLESSINGS,
    MYTH_BLESSINGS,
    BIRTHDAY_BLESSINGS,
    CHECKIN_REMINDERS,
)

tz = pytz.timezone(TIMEZONE)

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)

# 💾 DB
from database import conn, c

# ==========================
# 💰 經濟系統
# ==========================


def ensure_user(user_id):

    c.execute(
        """
        INSERT OR IGNORE INTO users (user_id)
        VALUES (?)
        """,
        (str(user_id),),
    )

    conn.commit()


def get_money(user_id):

    ensure_user(user_id)

    c.execute(
        """
        SELECT money
        FROM users
        WHERE user_id = ?
        """,
        (str(user_id),),
    )

    row = c.fetchone()

    return row[0] if row else 0


def add_money(user_id, amount):

    ensure_user(user_id)

    c.execute(
        """
        UPDATE users
        SET money = money + ?
        WHERE user_id = ?
        """,
        (amount, str(user_id)),
    )

    conn.commit()


def remove_money(user_id, amount):

    ensure_user(user_id)

    c.execute(
        """
        UPDATE users
        SET money = CASE
            WHEN money >= ? THEN money - ?
            ELSE 0
        END
        WHERE user_id = ?
        """,
        (amount, amount, str(user_id)),
    )

    conn.commit()


# 💜 老公資料表
c.execute("""
CREATE TABLE IF NOT EXISTS husbands (
    husband_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE
)
""")

# 💜 玩家收藏老公
c.execute("""
CREATE TABLE IF NOT EXISTS user_husbands (
    user_id TEXT,
    husband_id INTEGER,
    PRIMARY KEY(user_id, husband_id)
)
""")


# ==========================
# 🌙 抽獎系統
# ==========================

c.execute("""
CREATE TABLE IF NOT EXISTS lotteries (

    message_id TEXT PRIMARY KEY,

    channel_id TEXT NOT NULL,

    host_id TEXT NOT NULL,

    prize_type TEXT DEFAULT 'custom',

    prize_value TEXT NOT NULL,

    note TEXT,

    message TEXT,

    winner_count INTEGER NOT NULL,

    entry_fee INTEGER DEFAULT 0,

    end_time TEXT NOT NULL,

    status TEXT DEFAULT 'running',

    created_at TEXT NOT NULL

)
""")

c.execute("""
CREATE TABLE IF NOT EXISTS lottery_entries (

    message_id TEXT NOT NULL,

    user_id TEXT NOT NULL,

    PRIMARY KEY (
        message_id,
        user_id
    )

)
""")
try:
    c.execute("ALTER TABLE lotteries ADD COLUMN note TEXT")
except sqlite3.OperationalError:
    pass

try:
    c.execute("ALTER TABLE lotteries ADD COLUMN message TEXT")
except sqlite3.OperationalError:
    pass

# 舊資料庫安全補上抽獎類型與付費抽獎金額欄位
lottery_columns = {row[1] for row in c.execute("PRAGMA table_info(lotteries)").fetchall()}
if "prize_type" not in lottery_columns:
    c.execute("ALTER TABLE lotteries ADD COLUMN prize_type TEXT DEFAULT 'custom'")
if "entry_fee" not in lottery_columns:
    c.execute("ALTER TABLE lotteries ADD COLUMN entry_fee INTEGER DEFAULT 0")

conn.commit()

c.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    money INTEGER DEFAULT 0,
    level INTEGER DEFAULT 1,
    exp INTEGER DEFAULT 0,
    checkin_total INTEGER DEFAULT 0,
    checkin_streak INTEGER DEFAULT 0,
    last_checkin TEXT,
    birthday TEXT,
    birth_year INTEGER,
    last_work TEXT,
    last_adventure TEXT
)
""")

# ==========================
# 🌙 計算抽獎結束時間
# ==========================


def get_lottery_end_time(amount: int, unit: str):

    now = datetime.now()

    unit = unit.upper()

    if unit == "S":
        return now + timedelta(seconds=amount)

    elif unit == "M":
        return now + timedelta(minutes=amount)

    elif unit == "H":
        return now + timedelta(hours=amount)

    elif unit == "D":
        return now + timedelta(days=amount)

    else:
        return None


# ==========================
# 🌙 努努幣抽獎 Modal
# ==========================


class MoneyLotteryModal(discord.ui.Modal, title="💰 努努幣抽獎"):

    money = discord.ui.TextInput(
        label="💰 努努幣數量", placeholder="例如：5000", required=True, max_length=10
    )

    winners = discord.ui.TextInput(
        label="👥 中獎人數", placeholder="例如：3", required=True, max_length=3
    )

    time = discord.ui.TextInput(
        label="⏰ 抽獎時間", placeholder="例如：10", required=True, max_length=5
    )

    unit = discord.ui.TextInput(
        label="🕒 時間單位",
        placeholder="請輸入 S、M、H、D",
        required=True,
        max_length=1,
    )

    # ==========================
    # 🌙 抽獎確認
    # ==========================
    async def on_submit(self, interaction: discord.Interaction):

        # -------------------------
        # 驗證資料
        # -------------------------

        try:
            money = int(self.money.value)
            winners = int(self.winners.value)
            time_amount = int(self.time.value)

        except ValueError:

            await interaction.response.send_message(
                "❌ 請輸入正確的數字。", ephemeral=True
            )
            return

        unit = self.unit.value.upper()

        end_time = get_lottery_end_time(time_amount, unit)

        if end_time is None:

            await interaction.response.send_message(
                "❌ 時間單位只能輸入 S、M、H、D。", ephemeral=True
            )
            return

        timestamp = int(end_time.timestamp())

        # -------------------------
        # 建立 Embed
        # -------------------------

        embed = discord.Embed(title="🎉 Moon Bot 抽獎", color=0xF1C40F)

        embed.add_field(name="🎁 獎品", value=f"💰 努努幣 {money:,}", inline=False)

        embed.add_field(name="👥 中獎人數", value=f"{winners} 人", inline=True)

        embed.add_field(name="👤 主辦人", value=interaction.user.mention, inline=True)

        embed.add_field(
            name="⏰ 抽獎截止",
            value=f"<t:{timestamp}:F>",
            inline=False,
        )

        embed.add_field(name="📌 狀態", value="🟢 進行中", inline=False)

        embed.set_footer(text="點擊下方按鈕即可參加抽獎")

        # -------------------------
        # 發送抽獎
        # -------------------------

        message = await interaction.channel.send(
            content=f"<@&{LOTTERY_PING_ROLE}>", embed=embed, view=LotteryView()
        )

        # -------------------------
        # 寫入資料庫
        # -------------------------

        c.execute(
            """
            INSERT INTO lotteries (
                message_id,
                channel_id,
                host_id,
                prize_type,
                prize_value,
                winner_count,
                end_time,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(message.id),
                str(interaction.channel.id),
                str(interaction.user.id),
                "money",
                str(money),
                winners,
                end_time.isoformat(),
                "running",
                datetime.now().isoformat(),
            ),
        )

        conn.commit()

        # -------------------------
        # 完成
        # -------------------------

        await interaction.response.send_message("✅ 抽獎建立成功！", ephemeral=True)


# ==========================
# 🌙 抽獎按鈕
# ==========================


class LotteryView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)

    # ==========================
    # 🎉 參加抽獎
    # ==========================

    @discord.ui.button(
        label="🎉 參加抽獎（0）",
        style=discord.ButtonStyle.success,
        custom_id="lottery_join",
    )
    async def join_lottery(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):

        # -------------------------
        # 取得抽獎 ID
        # -------------------------

        message_id = str(interaction.message.id)
        user_id = str(interaction.user.id)

        # 確認抽獎狀態；付費抽獎需先檢查玩家餘額
        c.execute(
            "SELECT prize_type, entry_fee, status FROM lotteries WHERE message_id=?",
            (message_id,),
        )
        lottery_info = c.fetchone()
        if not lottery_info or lottery_info[2] != "running":
            await interaction.response.send_message(
                "🔒 本次抽獎已結束或不存在。", ephemeral=True
            )
            return

        prize_type, entry_fee, _ = lottery_info
        if prize_type == "paid":
            entry_fee = int(entry_fee or 0)
            balance = get_money(user_id)
            if balance < entry_fee:
                await interaction.response.send_message(
                    f"❌ 努努幣不足，參加本次抽獎需要 **{entry_fee:,}**，\n"
                    f"你目前有 **{balance:,}**，還差 **{entry_fee - balance:,}**。",
                    ephemeral=True,
                )
                return

        # -------------------------
        # 是否已參加
        # -------------------------

        c.execute(
            """
            SELECT 1
            FROM lottery_entries
            WHERE message_id = ?
            AND user_id = ?
            """,
            (message_id, user_id),
        )

        if c.fetchone():

            await interaction.response.send_message(
                "⚠️ 你已經參加過本次抽獎。", ephemeral=True
            )
            return

        # -------------------------
        # 加入抽獎
        # -------------------------

        c.execute(
            """
            INSERT INTO lottery_entries (
                message_id,
                user_id
            )
            VALUES (?, ?)
            """,
            (message_id, user_id),
        )

        conn.commit()

        # -------------------------
        # 更新參加人數
        # -------------------------

        c.execute(
            """
            SELECT COUNT(*)
            FROM lottery_entries
            WHERE message_id = ?
            """,
            (message_id,),
        )

        total = c.fetchone()[0]

        self.children[0].label = f"🎉 參加抽獎（{total}）"

        await interaction.message.edit(view=self)

        # -------------------------
        # 完成
        # -------------------------

        await interaction.response.send_message(
            "✅ 已成功參加抽獎！\n\n祝你好運 🍀", ephemeral=True
        )

    # ==========================
    # 👥 查看名單
    # ==========================

    @discord.ui.button(
        label="👥 查看名單",
        style=discord.ButtonStyle.secondary,
        custom_id="lottery_list",
    )
    async def view_members(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):

        # -------------------------
        # 取得抽獎 ID
        # -------------------------

        message_id = str(interaction.message.id)

        # -------------------------
        # 查詢參加者
        # -------------------------

        c.execute(
            """
            SELECT user_id
            FROM lottery_entries
            WHERE message_id = ?
            ORDER BY rowid ASC
            """,
            (message_id,),
        )

        rows = c.fetchall()

        if not rows:

            await interaction.response.send_message(
                "📋 目前還沒有人參加本次抽獎。", ephemeral=True
            )
            return

        member_list = []

        for index, (user_id,) in enumerate(rows, start=1):

            member = interaction.guild.get_member(int(user_id))

            if member:

                member_list.append(f"`{index:02}`｜{member.mention}")

        text = "\n".join(member_list)

        embed = discord.Embed(title="👥 抽獎參加名單", description=text, color=0x5865F2)

        embed.add_field(
            name="📊 參加人數", value=f"**{len(member_list)} 人**", inline=False
        )

        embed.set_footer(text="Moon Bot Lottery")

        await interaction.response.send_message(embed=embed, ephemeral=True)


    # ==========================
    # 🛑 結束抽獎（僅管理員）
    # ==========================

    @discord.ui.button(
        label="🛑 結束抽獎",
        style=discord.ButtonStyle.danger,
        custom_id="lottery_manual_end",
    )
    async def manual_end_lottery(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):

        if interaction.user.id not in LOTTERY_MANAGERS:
            await interaction.response.send_message(
                "❌ 只有抽獎管理員可以結束抽獎。", ephemeral=True
            )
            return

        message_id = str(interaction.message.id)

        c.execute(
            "SELECT status FROM lotteries WHERE message_id=?",
            (message_id,),
        )
        lottery = c.fetchone()

        if not lottery:
            await interaction.response.send_message(
                "❌ 找不到本次抽獎資料。", ephemeral=True
            )
            return

        if lottery[0] != "running":
            await interaction.response.send_message(
                "🔒 本次抽獎已經結束。", ephemeral=True
            )
            return

        await interaction.response.send_message(
            "⚠️ 確定要提前結束本次抽獎嗎？\n"
            "確認後會立即抽出中獎者，且無法恢復。",
            view=ConfirmManualLotteryEndView(message_id),
            ephemeral=True,
        )


# ==========================
# ⚠️ 確認提前結束抽獎
# ==========================

class ConfirmManualLotteryEndView(discord.ui.View):

    def __init__(self, message_id):
        super().__init__(timeout=60)
        self.message_id = str(message_id)

    @discord.ui.button(label="✅ 確認結束並開獎", style=discord.ButtonStyle.danger)
    async def confirm_end(self, interaction: discord.Interaction, button: discord.ui.Button):

        if interaction.user.id not in LOTTERY_MANAGERS:
            await interaction.response.send_message(
                "❌ 只有抽獎管理員可以結束抽獎。", ephemeral=True
            )
            return

        c.execute(
            "SELECT status FROM lotteries WHERE message_id=?",
            (self.message_id,),
        )
        lottery = c.fetchone()

        if not lottery or lottery[0] != "running":
            await interaction.response.edit_message(
                content="🔒 本次抽獎已經結束或不存在。", view=None
            )
            return

        await interaction.response.edit_message(
            content="⏳ 正在提前結束抽獎並開獎……", view=None
        )

        await finish_lottery(self.message_id)

    @discord.ui.button(label="❌ 取消", style=discord.ButtonStyle.secondary)
    async def cancel_end(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content="✅ 已取消結束抽獎。", view=None
        )


# ==========================
# 🌙 抽獎獎品選擇
# ==========================


class PrizeSelectView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=180)

    # -------------------------
    # 💰 努努幣
    # -------------------------

    @discord.ui.button(
        label="💰 努努幣",
        style=discord.ButtonStyle.success,
        row=0,
    )
    async def money(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_modal(MoneyLotteryModal())

    # -------------------------
    # 🎨 人設圖
    # -------------------------

    @discord.ui.button(
        label="🎨 人設圖",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def image(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_modal(ImageLotteryModal())

    # -------------------------
    # 💕 合照
    # -------------------------

    @discord.ui.button(
        label="💕 合照",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def couple(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_modal(CoupleLotteryModal())

    # -------------------------
    # 📝 自訂
    # -------------------------

    @discord.ui.button(
        label="📝 自訂",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def custom(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_modal(CustomLotteryModal())

    # -------------------------
    # 💸 努努幣付費抽獎
    # -------------------------

    @discord.ui.button(
        label="💸 努努幣付費抽獎",
        style=discord.ButtonStyle.success,
        row=1,
    )
    async def paid(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(PaidLotteryModal())


# ==========================
# 🌙 努努幣付費抽獎 Modal
# ==========================

class PaidLotteryModal(discord.ui.Modal, title="💰 努努幣付費抽獎"):

    prize = discord.ui.TextInput(
        label="🎁 抽獎名稱", placeholder="例如：限定角色名額", required=True, max_length=100
    )
    winners = discord.ui.TextInput(
        label="👥 中獎人數", placeholder="例如：3", required=True, max_length=3
    )
    time = discord.ui.TextInput(
        label="⏰ 抽獎時間", placeholder="例如：10", required=True, max_length=5
    )
    unit = discord.ui.TextInput(
        label="🕒 時間單位（S/M/H/D）", placeholder="M", required=True, max_length=1
    )
    fee = discord.ui.TextInput(
        label="💰 中獎扣除努努幣", placeholder="例如：5000", required=True, max_length=10
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            winners = int(self.winners.value)
            duration = int(self.time.value)
            fee = int(self.fee.value)
        except ValueError:
            await interaction.response.send_message(
                "❌ 中獎人數、時間與扣款金額都必須是數字。", ephemeral=True
            )
            return

        if winners < 1 or duration < 1 or fee < 1:
            await interaction.response.send_message(
                "❌ 中獎人數、抽獎時間與扣款金額都必須大於 0。", ephemeral=True
            )
            return

        unit = self.unit.value.strip().upper()
        end_time = get_lottery_end_time(duration, unit)
        if end_time is None:
            await interaction.response.send_message(
                "❌ 時間單位只能輸入 S、M、H、D。", ephemeral=True
            )
            return

        timestamp = int(end_time.timestamp())
        embed = discord.Embed(title="💰 努努幣付費抽獎", color=0xF1C40F)
        embed.add_field(name="🎁 抽獎名稱", value=self.prize.value.strip(), inline=False)
        embed.add_field(name="👥 中獎人數", value=f"{winners} 人", inline=True)
        embed.add_field(name="💸 中獎扣款", value=f"每位中獎者 {fee:,} 努努幣", inline=True)
        embed.add_field(name="👤 主辦人", value=interaction.user.mention, inline=True)
        embed.add_field(name="⏰ 抽獎截止", value=f"<t:{timestamp}:F>\n<t:{timestamp}:R>", inline=False)
        embed.add_field(name="📌 狀態", value="🟢 進行中", inline=False)
        embed.set_footer(text=f"參加前需持有至少 {fee:,} 努努幣；只有確認中獎者才會扣款")

        lottery_message = await interaction.channel.send(
            content=f"<@&{LOTTERY_PING_ROLE}>", embed=embed, view=LotteryView()
        )
        c.execute(
            """
            INSERT INTO lotteries (
                message_id, channel_id, host_id, prize_type, prize_value,
                winner_count, entry_fee, end_time, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(lottery_message.id), str(interaction.channel.id),
                str(interaction.user.id), "paid", self.prize.value.strip(),
                winners, fee, end_time.isoformat(), "running", datetime.now().isoformat(),
            ),
        )
        conn.commit()
        await interaction.response.send_message("✅ 努努幣付費抽獎建立成功！", ephemeral=True)


# ==========================
# 🌙 人設圖抽獎 Modal
# ==========================


class ImageLotteryModal(discord.ui.Modal, title="🎨 人設圖抽獎"):

    winners = discord.ui.TextInput(
        label="👥 中獎人數",
        placeholder="例如：1",
        required=True,
        max_length=3,
    )

    time = discord.ui.TextInput(
        label="⏰ 抽獎時間",
        placeholder="例如：10",
        required=True,
        max_length=5,
    )

    unit = discord.ui.TextInput(
        label="🕒 時間單位",
        placeholder="請輸入 S、M、H、D",
        required=True,
        max_length=1,
    )

    # ==========================
    # 🌙 建立抽獎
    # ==========================

    async def on_submit(self, interaction: discord.Interaction):

        # -------------------------
        # 驗證資料
        # -------------------------

        try:

            winners = int(self.winners.value)
            time_amount = int(self.time.value)

        except ValueError:

            await interaction.response.send_message(
                "❌ 請輸入正確的數字。",
                ephemeral=True,
            )
            return

        unit = self.unit.value.upper()

        end_time = get_lottery_end_time(time_amount, unit)

        if end_time is None:

            await interaction.response.send_message(
                "❌ 時間單位只能輸入 S、M、H、D。",
                ephemeral=True,
            )
            return

        timestamp = int(end_time.timestamp())

        # -------------------------
        # 建立 Embed
        # -------------------------

        embed = discord.Embed(
            title="🎉 Moon Bot 抽獎",
            color=0xF1C40F,
        )

        embed.add_field(
            name="🎁 獎品",
            value="🎨 隨機風格人設圖",
            inline=False,
        )

        embed.add_field(
            name="👥 中獎人數",
            value=f"{winners} 人",
            inline=True,
        )

        embed.add_field(
            name="👤 主辦人",
            value=interaction.user.mention,
            inline=True,
        )

        embed.add_field(
            name="⏰ 抽獎截止",
            value=f"<t:{timestamp}:F>\n<t:{timestamp}:R>",
            inline=False,
        )

        embed.add_field(
            name="📌 狀態",
            value="🟢 進行中",
            inline=False,
        )

        embed.set_footer(text="點擊下方按鈕即可參加抽獎")

        # -------------------------
        # 發送抽獎
        # -------------------------

        message = await interaction.channel.send(
            content=f"<@&{LOTTERY_PING_ROLE}>",
            embed=embed,
            view=LotteryView(),
        )

        # -------------------------
        # 寫入資料庫
        # -------------------------

        c.execute(
            """
            INSERT INTO lotteries (
                message_id,
                channel_id,
                host_id,
                prize_type,
                prize_value,
                winner_count,
                end_time,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(message.id),
                str(interaction.channel.id),
                str(interaction.user.id),
                "image",
                "隨機風格人設圖",
                winners,
                end_time.isoformat(),
                "running",
                datetime.now().isoformat(),
            ),
        )

        conn.commit()

        # -------------------------
        # 完成
        # -------------------------

        await interaction.response.send_message(
            "✅ 人設圖抽獎建立成功！",
            ephemeral=True,
        )


# ==========================
# 🌙 合照抽獎 Modal
# ==========================


class CoupleLotteryModal(discord.ui.Modal, title="💕 合照抽獎"):

    winners = discord.ui.TextInput(
        label="👥 中獎人數",
        placeholder="例如：1",
        required=True,
        max_length=3,
    )

    time = discord.ui.TextInput(
        label="⏰ 抽獎時間",
        placeholder="例如：10",
        required=True,
        max_length=5,
    )

    unit = discord.ui.TextInput(
        label="🕒 時間單位",
        placeholder="請輸入 S、M、H、D",
        required=True,
        max_length=1,
    )

    note = discord.ui.TextInput(
        label="📝 備註（選填）",
        placeholder="例如：快閃抽獎、限定哪位媽咪角色等...",
        required=False,
        style=discord.TextStyle.paragraph,
        max_length=500,
    )

    # ==========================
    # 🌙 建立抽獎
    # ==========================

    async def on_submit(self, interaction: discord.Interaction):

        # -------------------------
        # 驗證資料
        # -------------------------

        try:

            winners = int(self.winners.value)
            time_amount = int(self.time.value)

        except ValueError:

            await interaction.response.send_message(
                "❌ 請輸入正確的數字。",
                ephemeral=True,
            )
            return

        unit = self.unit.value.upper()
        note = self.note.value.strip()

        end_time = get_lottery_end_time(time_amount, unit)

        if end_time is None:

            await interaction.response.send_message(
                "❌ 時間單位只能輸入 S、M、H、D。",
                ephemeral=True,
            )
            return

        timestamp = int(end_time.timestamp())

        # -------------------------
        # 建立 Embed
        # -------------------------

        embed = discord.Embed(
            title="🎉 Moon Bot 抽獎",
            color=0xF1C40F,
        )

        embed.add_field(
            name="🎁 獎品",
            value="💕 與喜愛角色合照",
            inline=False,
        )

        if note:
            embed.add_field(
                name="📝 備註",
                value=note,
                inline=False,
            )

        embed.add_field(
            name="👥 中獎人數",
            value=f"{winners} 人",
            inline=True,
        )

        embed.add_field(
            name="👤 主辦人",
            value=interaction.user.mention,
            inline=True,
        )

        embed.add_field(
            name="⏰ 抽獎截止",
            value=f"<t:{timestamp}:F>\n<t:{timestamp}:R>",
            inline=False,
        )

        embed.add_field(
            name="📌 狀態",
            value="🟢 進行中",
            inline=False,
        )

        embed.set_footer(text="點擊下方按鈕即可參加抽獎")

        # -------------------------
        # 發送抽獎
        # -------------------------

        message = await interaction.channel.send(
            content=f"<@&{LOTTERY_PING_ROLE}>",
            embed=embed,
            view=LotteryView(),
        )

        # -------------------------
        # 寫入資料庫
        # -------------------------

        c.execute(
            """
            INSERT INTO lotteries (
                message_id,
                channel_id,
                host_id,
                prize_type,
                prize_value,
                winner_count,
                end_time,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(message.id),
                str(interaction.channel.id),
                str(interaction.user.id),
                "couple",
                "與喜愛角色合照",
                winners,
                end_time.isoformat(),
                "running",
                datetime.now().isoformat(),
            ),
        )

        conn.commit()

        # -------------------------
        # 完成
        # -------------------------

        await interaction.response.send_message(
            "✅ 合照抽獎建立成功！",
            ephemeral=True,
        )


# ==========================
# 🌙 自訂抽獎 Modal
# ==========================


class CustomLotteryModal(discord.ui.Modal, title="📝 自訂抽獎"):

    prize = discord.ui.TextInput(
        label="🎁 獎品內容",
        placeholder="例如：Discord Nitro 一個月",
        required=True,
        max_length=100,
    )

    winners = discord.ui.TextInput(
        label="👥 中獎人數",
        placeholder="例如：1",
        required=True,
        max_length=3,
    )

    time = discord.ui.TextInput(
        label="⏰ 抽獎時間",
        placeholder="例如：10",
        required=True,
        max_length=5,
    )

    unit = discord.ui.TextInput(
        label="🕒 時間單位",
        placeholder="請輸入 S、M、H、D",
        required=True,
        max_length=1,
    )

    message = discord.ui.TextInput(
        label="📩 中獎通知（選填）",
        placeholder="這段文字將私訊給中獎者...",
        required=False,
        style=discord.TextStyle.paragraph,
        max_length=1000,
    )

    async def on_submit(self, interaction: discord.Interaction):

        # -------------------------
        # 取得輸入資料
        # -------------------------

        try:
            winners = int(self.winners.value)
            duration = int(self.time.value)
        except ValueError:
            await interaction.response.send_message(
                "❌ 中獎人數與時間必須是數字！",
                ephemeral=True,
            )
            return

        unit = self.unit.value.upper()
        custom_message = self.message.value.strip()

        # -------------------------
        # 計算結束時間
        # -------------------------

        if unit == "S":
            end_time = datetime.utcnow() + timedelta(seconds=duration)
        elif unit == "M":
            end_time = datetime.utcnow() + timedelta(minutes=duration)
        elif unit == "H":
            end_time = datetime.utcnow() + timedelta(hours=duration)
        elif unit == "D":
            end_time = datetime.utcnow() + timedelta(days=duration)
        else:
            await interaction.response.send_message(
                "❌ 時間單位只能輸入 S、M、H、D！",
                ephemeral=True,
            )
            return

        timestamp = int(end_time.timestamp())

        # -------------------------
        # 建立 Embed
        # -------------------------

        embed = discord.Embed(
            title="🎉 Moon Bot 抽獎",
            color=0xF1C40F,
        )

        embed.add_field(
            name="🎁 獎品",
            value=self.prize.value,
            inline=False,
        )

        embed.add_field(
            name="👥 中獎人數",
            value=f"{winners} 人",
            inline=True,
        )

        embed.add_field(
            name="👤 主辦人",
            value=interaction.user.mention,
            inline=True,
        )

        embed.add_field(
            name="⏰ 抽獎截止",
            value=f"<t:{timestamp}:F>\n<t:{timestamp}:R>",
            inline=False,
        )

        embed.add_field(
            name="📌 狀態",
            value="🟢 進行中",
            inline=False,
        )

        embed.set_footer(text="點擊下方按鈕即可參加抽獎")

        # -------------------------
        # 發送抽獎
        # -------------------------

        lottery_message = await interaction.channel.send(
            content=f"<@&{LOTTERY_PING_ROLE}>",
            embed=embed,
            view=LotteryView(),
        )

        # -------------------------
        # 寫入資料庫
        # -------------------------

        c.execute(
            """
            INSERT INTO lotteries (
                message_id,
                channel_id,
                host_id,
                prize_type,
                prize_value,
                message,
                winner_count,
                end_time,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(lottery_message.id),
                str(interaction.channel.id),
                str(interaction.user.id),
                "custom",
                self.prize.value,
                custom_message,
                winners,
                end_time.isoformat(),
                "running",
                datetime.now().isoformat(),
            ),
        )

        conn.commit()

        # -------------------------
        # 完成
        # -------------------------

        await interaction.response.send_message(
            "✅ 自訂抽獎建立成功！",
            ephemeral=True,
        )


c.execute("""
CREATE TABLE IF NOT EXISTS inventory (
    user_id TEXT,
    item_id INTEGER,
    amount INTEGER
)
""")

c.execute("""
CREATE TABLE IF NOT EXISTS money_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id TEXT,
    target_id TEXT,
    amount INTEGER,
    type TEXT,
    time TEXT
)
""")

c.execute("""
CREATE TABLE IF NOT EXISTS daily_event (
    date TEXT PRIMARY KEY,
    game TEXT,
    multiplier INTEGER
)
""")

c.execute("""
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
)
""")

husband_list = [
    "黎晝",
    "溫執紃",
    "諾耶·卡米爾",
    "瑟安",
    "穆梓赫",
    "穆禹昂",
    "韓沉",
    "路西恩",
    "賽拉斯",
    "維克托",
    "奧爾登",
    "伊萊亞斯",
    "穆宇曄",
    "穆宇辰",
    "司御蓮",
    "月真靜",
    "夜鷹瀨",
    "月城靜真",
    "黑瀨鷹夜",
    "御影蓮司",
    "若無",
    "黎沐昊",
    "杜洛",
    "杜楓",
    "鍾緹歐",
    "何硯希",
    "穆彥珩",
    "穆薩爾",
    "梁凱",
    "戚孟洋",
    "邢子言",
    "彌愷揚",
    "祁安",
    "祁羯",
    "樂央",
    "藍書禾",
    "席靖宥",
    "閔孝杰",
    "赫野",
    "玄隸",
]

for husband in husband_list:

    c.execute(
        """
        INSERT OR IGNORE INTO husbands (name)
        VALUES (?)
    """,
        (husband,),
    )

conn.commit()

# ===============================
# 🌙 Moon 入群審核系統
# ===============================


class ReviewPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="📝 開始申請", style=discord.ButtonStyle.green, custom_id="review_start"
    )
    async def review_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):

        await create_review_ticket(interaction)


# ==========================
# 🌙 建立入群審核 Ticket
# ==========================


async def create_review_ticket(interaction: discord.Interaction):

    guild = interaction.guild
    member = interaction.user

    # 取得分類
    category = guild.get_channel(REVIEW_CATEGORY)

    if category is None:
        await interaction.response.send_message("❌ 找不到審核分類。", ephemeral=True)
        return

    # ==========================
    # 防止重複建立 Ticket
    # ==========================

    for channel in category.text_channels:

        if channel.topic is None:
            continue

        if f"Applicant={member.id}" in channel.topic:

            await interaction.response.send_message(
                "❌ 你目前已有一張審核 Ticket，請等待管理員處理。", ephemeral=True
            )
            return

    # ==========================
    # 建立權限
    # ==========================

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        member: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            attach_files=True,
            embed_links=True,
            read_message_history=True,
        ),
        guild.me: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_channels=True,
            manage_messages=True,
            read_message_history=True,
        ),
    }

    # ==========================
    # 審核組
    # ==========================

    review_role = guild.get_role(REVIEW_ROLE)

    if review_role:

        overwrites[review_role] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_messages=True,
            read_message_history=True,
        )

    # ==========================
    # 建立 Ticket
    # ==========================

    ticket = await guild.create_text_channel(
        name=f"📋｜審核-{member.display_name}",
        category=category,
        overwrites=overwrites,
        topic=(f"Applicant={member.id}\n" f"Status=Pending"),
    )

    # -------------------------
    # 發送審核訊息
    # -------------------------

    message = await send_review_message(ticket, member)

    # -------------------------
    # 更新 Ticket Topic
    # -------------------------

    await ticket.edit(
        topic=(f"Applicant={member.id}\n" f"Status=Pending\n" f"Message={message.id}")
    )

    # -------------------------
    # 回覆使用者
    # -------------------------

    await interaction.response.send_message(
        f"✅ 已成功建立審核 Ticket：{ticket.mention}", ephemeral=True
    )


# ==========================
# 🌙 取得 Ticket 申請人
# ==========================


async def get_ticket_member(channel: discord.TextChannel):

    if channel.topic is None:
        return None

    user_id = None

    for line in channel.topic.split("\n"):
        if line.startswith("Applicant="):
            user_id = int(line.replace("Applicant=", ""))
            break

    if user_id is None:
        return None

    return channel.guild.get_member(user_id)


# ==========================
# 🌙 取得審核 Embed 訊息
# ==========================


async def get_review_message(channel: discord.TextChannel):

    if channel.topic is None:
        return None

    message_id = None

    for line in channel.topic.split("\n"):

        if line.startswith("Message="):
            message_id = int(line.replace("Message=", ""))
            break

    if message_id is None:
        return None

    try:
        message = await channel.fetch_message(message_id)
        return message

    except discord.NotFound:
        return None


# ==========================
# 🌙 更新審核 Embed
# ==========================


async def update_review_embed(
    channel: discord.TextChannel, reviewer: discord.Member, status: str
):

    message = await get_review_message(channel)

    if message is None:
        return

    embed = message.embeds[0]

    timestamp = int(datetime.now().timestamp())

    # 👤 申請人（保持不變）
    applicant = embed.fields[0].value

    # 📌 審核狀態
    embed.set_field_at(1, name="📌 審核狀態", value=status, inline=True)

    # 👮 審核人
    embed.set_field_at(2, name="👮 審核人", value=reviewer.mention, inline=True)

    # 🕒 建立時間（保持原本）
    created_time = embed.fields[3].value

    embed.set_field_at(3, name="🕒 建立時間", value=created_time, inline=False)

    # ✅ 通過時間
    if len(embed.fields) == 4:

        embed.add_field(name="✅ 通過時間", value=f"<t:{timestamp}:F>", inline=False)

    else:

        embed.set_field_at(
            4, name="✅ 通過時間", value=f"<t:{timestamp}:F>", inline=False
        )

    await message.edit(embed=embed, view=ReviewManageView(disabled=True))


# ==========================
# 🌙 發送審核訊息
# ==========================


async def send_review_message(channel: discord.TextChannel, member: discord.Member):

    review_role = channel.guild.get_role(REVIEW_ROLE)

    # --------------------------
    # 通知申請者與審核組
    # --------------------------

    if review_role:
        mention_message = await channel.send(f"{member.mention} {review_role.mention}")
    else:
        mention_message = await channel.send(member.mention)

    await mention_message.delete(delay=3)

    # --------------------------
    # 入群審核 Embed
    # --------------------------

    timestamp = int(datetime.now().timestamp())

    review_embed = discord.Embed(title="📂 極曜月葵｜資料提交", color=0xC77DFF)

    review_embed.add_field(name="👤 申請人", value=member.mention, inline=False)

    review_embed.add_field(name="📌 審核狀態", value="🟡 等待審核", inline=True)

    review_embed.add_field(name="👮 審核人", value="等待審核", inline=True)

    review_embed.add_field(name="🕒 建立時間", value=f"<t:{timestamp}:F>", inline=False)

    review_embed.description = (
        "════════════════════\n\n"
        "📤 **請將以下資料上傳至此頻道**\n\n"
        "📸 四位媽咪其中一位角色聊天截圖\n\n"
        "🎮 **角色資格需求（以下三項符合其中一項即可）：**\n\n"
        "✅ C 台角色等級達 **15 等**\n"
        "✅ T 台角色等級達 **2 等**\n"
        "✅ B 台角色親密度達 **250**\n\n"
        "📸 請上傳符合上述任一條件的角色截圖\n\n"
        "📱 **追蹤媽咪們的 Instagram（四位都要追蹤哦）請提供已追蹤的截圖**\n\n"
        "<a:emoji_16:1506410360335372299> "
        "[韓馨媽咪的 𝕀𝔾](https://www.instagram.com/hanxin_0410_?igsh=czBnczRwbXdnNmht&utm_source=qr)\n\n"
        "<a:emoji_16:1506410360335372299> "
        "[星弦媽咪的 𝕀𝔾](https://www.instagram.com/xingxian1226?igsh=bTV5NTUzZ3Q0bHFr&utm_source=qr)\n\n"
        "<a:emoji_16:1506410360335372299> "
        "[小小貓媽咪的 𝕀𝔾](https://www.instagram.com/ha.na_999?igsh=bDBvc24zbW82dWF1&utm_source=qr)\n\n"
        "<a:emoji_16:1506410360335372299> "
        "[若曦璃媽咪的 𝕀𝔾](https://www.instagram.com/cixli042?igsh=MTkweDQ5cTgxMWg2MQ%3D%3D&utm_source=qr)\n\n"
        "════════════════════\n\n"
        "📌 上傳完成後，\n"
        "請耐心等待管理員審核即可。"
    )
    message = await channel.send(embed=review_embed, view=ReviewManageView())

    # --------------------------
    # 🖼️ 發送申請範例圖片（獨立訊息）
    # --------------------------

    example_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review_examples")
    example_files = [
        "instagram_xingxian.jpg",
        "instagram_hana.jpg",
        "instagram_cixli.jpg",
        "instagram_hanxin.jpg",
        "game_intimacy_example.jpg",
    ]

    try:
        attachments = [
            discord.File(os.path.join(example_dir, filename), filename=filename)
            for filename in example_files
        ]

        await channel.send(
            content="📷 **範例圖如下：**",
            files=attachments,
        )

    except (FileNotFoundError, discord.Forbidden, discord.HTTPException) as e:
        print(f"⚠️ 發送入群審核範例圖片失敗：{e}")

    return message


# ==========================
# 💌 審核通過後自動歡迎
# ==========================


async def send_approval_welcome(member: discord.Member):
    """給予正式身分組成功後，在指定頻道標記成員並發送歡迎文。"""
    channel_id = 1504815515795853432
    channel = bot.get_channel(channel_id)

    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            print(f"⚠️ 無法取得審核通過歡迎頻道：{e}")
            return

    if not isinstance(channel, discord.TextChannel):
        print("⚠️ 審核通過歡迎頻道不是文字頻道。")
        return

    # 分成數則訊息，避免超過 Discord 單則訊息的 2000 字限制。
    welcome_messages = [
        (
            f"{member.mention}\n\n"
            "寶寶歡迎加入我們<a:emoji_19:1506421760306843721>\n\n"
            "<a:emoji_33:1508534737130492017> <#1505049080483811449>\n"
            "<a:emoji_33:1508534737130492017> <#1505036923826343987>\n\n"
            "有不定時抽獎活動可以參加\n\n"
            "<a:emoji_33:1508534737130492017> <#1516119932230828134>\n\n"
            "想跟角色合照，但沒有人設圖的話可到人設圖區許願唷"
        ),
        (
            "<a:emoji_33:1508534737130492017> <#1504819731100602508>\n\n"
            "原本就有人設圖或是拿到人設圖後，想與角色合照的寶寶們，每個月"
            "<a:emoji_6:1506068565470740560> 號與 <a:emoji_6:1506068551075889322> "
            "<a:emoji_10:1506068645497798667> 號 可至合照許願區許願合照唷\n\n"
            "寶寶們，除了<a:emoji_6:1506068565470740560> 號與 "
            "<a:emoji_6:1506068551075889322> <a:emoji_10:1506068645497798667> "
            "能看得到此頻道，其餘時間不開放唷<a:47646heartspakles1:1513843546522910730>\n"
            "所以開放期間記得許願唷<a:24947hearts:1513834928352002139>\n"
            "錯過時間不會再補開唷，要等下一次許願日期才會開放唷"
            "<a:246789whitehearts:1513832647137165322>"
        ),
        (
            "<a:emoji_33:1508534737130492017> <#1504820063344267305>\n\n"
            "寶寶生日當天會有小小的禮物唷，禮物獎品不一定唷，再麻煩寶寶到下方的生日登記幫我們登記你的生日唷"
            "<a:24947hearts:1513834928352002139>\n\n"
            "<a:emoji_33:1508534737130492017> <#1516119757383008479>\n\n"
            "還有每日簽到不只可以領努努幣，連續簽到偶爾有獎勵活動唷，記得要簽到領努努幣，"
            "努努幣可商店購買與角色等專屬合照唷"
        ),
        (
            "<a:emoji_33:1508534737130492017> <#1516120502127694027>\n\n"
            "想要討論老公嗎？想要分享與老公們的對話嗎？\n"
            "可以到下面幾個頻道唷<a:24947hearts:1513834928352002139>\n"
            "快將你們與老公們甜甜的對話發上來唷<a:emoji_102:1515591871932399698>\n\n"
            "星弦媽咪的\n"
            "<a:emoji_33:1508534737130492017> <#1513762323150409738>\n\n"
            "若曦璃媽咪的\n"
            "<a:emoji_33:1508534737130492017> <#1513578172283621496>\n\n"
            "小貓媽咪的\n"
            "<a:emoji_33:1508534737130492017> <#1513760698658979870>\n\n"
            "韓馨媽咪的\n"
            "<a:emoji_33:1508534737130492017> <#1513759586899857478>\n\n"
            "再次歡迎寶寶加入我們<a:emoji_32:1508529055832739911>"
        ),
    ]

    try:
        for message_text in welcome_messages:
            await channel.send(
                message_text,
                allowed_mentions=discord.AllowedMentions(
                    users=True, roles=False, everyone=False
                ),
            )
    except (discord.Forbidden, discord.HTTPException) as e:
        print(f"⚠️ 發送審核通過歡迎文失敗：{e}")


# ==========================
# 🌙 審核管理按鈕
# ==========================


class ReviewManageView(discord.ui.View):

    def __init__(self, disabled=False):

        super().__init__(timeout=None)

        if disabled:

            for item in self.children:

                if item.custom_id == "review_approve":
                    item.disabled = True

    @discord.ui.button(
        label="🟢 通過", style=discord.ButtonStyle.success, custom_id="review_approve"
    )
    async def approve(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):

        # -------------------------
        # 權限檢查
        # -------------------------

        if interaction.user.id not in BOT_ADMINS:
            await interaction.response.send_message(
                "❌ 只有管理員可以使用此按鈕。", ephemeral=True
            )
            return

        member = await get_ticket_member(interaction.channel)

        if member is None:
            await interaction.response.send_message("❌ 找不到申請者。", ephemeral=True)
            return

        # -------------------------
        # 身分組
        # -------------------------

        pending_role = interaction.guild.get_role(PENDING_ROLE)

        member_roles = [interaction.guild.get_role(role_id) for role_id in MEMBER_ROLES]

        try:

            if pending_role:
                await member.remove_roles(pending_role, reason="入群審核通過")

            roles_to_add = [role for role in member_roles if role is not None]

            if roles_to_add:
                await member.add_roles(*roles_to_add, reason="入群審核通過")
                await send_approval_welcome(member)

        except discord.Forbidden:

            await interaction.response.send_message(
                "❌ Bot 沒有權限修改身分組。",
                ephemeral=True,
            )
            return

        # -------------------------
        # 更新 Topic
        # -------------------------

        if interaction.channel.topic:
            await interaction.channel.edit(
                topic=interaction.channel.topic.replace(
                    "Status=Pending", "Status=Approved"
                )
            )

        # -------------------------
        # 更新審核 Embed
        # -------------------------

        await update_review_embed(interaction.channel, interaction.user, "🟢 已通過")

        # -------------------------
        # 完成
        # -------------------------

        await interaction.response.defer()

    @discord.ui.button(
        label="⚫ 關閉", style=discord.ButtonStyle.danger, custom_id="review_close"
    )
    async def close_ticket(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):

        if interaction.user.id not in BOT_ADMINS:

            await interaction.response.send_message(
                "❌ 只有管理員可以使用此按鈕。", ephemeral=True
            )
            return

        await interaction.response.send_message(
            "⚠️ 確定要關閉這張 Ticket 嗎？", view=CloseTicketView(), ephemeral=True
        )


# ==========================
# 🌙 關閉 Ticket 確認
# ==========================


class CloseTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=60)

    @discord.ui.button(label="✅ 確認關閉", style=discord.ButtonStyle.danger)
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):

        if interaction.user.id not in BOT_ADMINS:

            await interaction.response.send_message(
                "❌ 只有管理員可以關閉 Ticket。", ephemeral=True
            )
            return

        await interaction.response.send_message(
            "⚫ Ticket 將於 **5 秒後** 關閉。", ephemeral=True
        )

        await asyncio.sleep(5)

        await interaction.channel.delete(reason=f"{interaction.user} 關閉入群審核")

    @discord.ui.button(label="取消", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):

        await interaction.response.edit_message(content="✅ 已取消關閉。", view=None)


# 🚀 啟動

@bot.event
async def on_ready():

    print(f"已登入：{bot.user}")

    # -------------------------
    # 永久 View（Persistent View）
    # -------------------------

    bot.add_view(ReviewPanelView())
    bot.add_view(ReviewManageView())
    bot.add_view(LotteryView())

    # 🌙 七夕限定盲盒
    setup_limited_lottery(bot)
    setup_moon_prize_lookup(bot)
    # 💌 媽咪專屬身分組
    setup_mommy_roles(bot)

    # 📝 角色考試系統
    setup_character_exam(bot)
    
    # 🌙 Moon Life
    setup_moon_life(bot, add_money=add_money)

    # 🧪 成就盲盒 Discord 測試系統
    await setup_achievement_box_test(bot)

    # 🎁 Moon Club 成就盲盒正式兌換流程（避免 on_ready 重複註冊）
    if not getattr(bot, "_achievement_redemption_setup", False):
        await setup_achievement_redemption(bot, conn)
        bot._achievement_redemption_setup = True
    
    # 🎓 角色考試系統
    setup_character_test(bot)

    # 🌸 獨立角色合照許願系統（公告、人設許願及開放排程）
    if not getattr(bot, "_photo_wish_setup", False):
        setup_photo_wish(bot)
        bot._photo_wish_setup = True

    try:
        synced = await bot.tree.sync()
        print(f"✅ 已同步 {len(synced)} 個 Slash Commands")
    except Exception as e:
        print(f"❌ 指令同步失敗：{e}")

    # 🎂 角色生日系統
    await setup_character_birthday(bot)

    try:
        synced = await bot.tree.sync()
        print(f"✅ 已同步 {len(synced)} 個 Slash Commands")
    except Exception as e:
        print(f"❌ 指令同步失敗：{e}")

    # 🎂 生日系統
    if not birthday_check.is_running():
        birthday_check.start()

    # 🌙 每日簽到提醒
    if not checkin_reminder.is_running():
        checkin_reminder.start()

    # 🎁 抽獎系統
    if not lottery_checker.is_running():
        lottery_checker.start()

@bot.tree.command(name="審核面板", description="發送入群審核面板")
async def review_panel(interaction: discord.Interaction):

    # 管理員限制
    if interaction.user.id not in BOT_ADMINS:

        await interaction.response.send_message(
            "❌ 只有管理員可以使用此指令。",
            ephemeral=True,
        )
        return
    embed = discord.Embed(
        title="🌙 極曜月葵｜新成員審核",
        description=(
            "歡迎加入 **極曜月葵 Discord**！\n\n"
            "為了維護社群品質，請先確認符合以下條件後，"
            "再點擊下方按鈕開始申請。\n\n"
            "════════════════════\n\n"
            "📸 **請提供以下四位媽咪其中一位角色的聊天截圖：**\n\n"
            "🌸 星弦媽咪\n"
            "🌸 韓馨媽咪\n"
            "🌸 小貓媽咪\n"
            "🌸 若曦璃媽咪\n\n"
            "════════════════════\n\n"
            "🎮 **角色資格需求**\n\n"
            "📸 以下三項條件，**符合其中一項即可：**\n"
            "✅ C 台角色等級達 **15 等**\n"
            "✅ T 台角色等級達 **2 等**\n"
            "✅ B 台角色親密度達 **250**\n\n"
            "📌 請提供符合上述任一條件的角色截圖。\n\n"
            "════════════════════\n\n"
            "📱 **追蹤媽咪們的 Instagram（四位都要追蹤哦）請提供已追蹤的截圖**\n\n"
            "<a:emoji_16:1506410360335372299> "
            "[韓馨媽咪的 𝕀𝔾](https://www.instagram.com/hanxin_0410_?igsh=czBnczRwbXdnNmht&utm_source=qr)\n\n"
            "<a:emoji_16:1506410360335372299> "
            "[星弦媽咪的 𝕀𝔾](https://www.instagram.com/xingxian1226?igsh=bTV5NTUzZ3Q0bHFr&utm_source=qr)\n\n"
            "<a:emoji_16:1506410360335372299> "
            "[小小貓媽咪的 𝕀𝔾](https://www.instagram.com/ha.na_999?igsh=bDBvc24zbW82dWF1&utm_source=qr)\n\n"
            "<a:emoji_16:1506410360335372299> "
            "[若曦璃媽咪的 𝕀𝔾](https://www.instagram.com/cixli042?igsh=MTkweDQ5cTgxMWg2MQ%3D%3D&utm_source=qr)\n\n"
            "════════════════════\n\n"
            "⚠️ **為維護審核公平性**\n\n"
            "請勿提供不實資訊或使用他人截圖，\n"
            "經查證屬實將取消審核資格。\n\n"
            "審核通過後，\n"
            "將由管理員協助修改正式身分組。"
        ),
        color=0xC77DFF,
    )

    embed.set_thumbnail(
        url=(
            interaction.guild.icon.url
            if interaction.guild.icon
            else discord.Embed.Empty
        )
    )

    embed.set_footer(text="Moon Bot v2｜入群審核系統")

    await interaction.channel.send(embed=embed, view=ReviewPanelView())

    await interaction.response.send_message(
        "✅ 已成功發送入群審核面板！", ephemeral=True
    )


# 🐰 簽到
@bot.tree.command(name="簽到")
async def checkin(interaction: discord.Interaction):

    # 🔒 限制頻道
    if interaction.channel.id != 1516120502127694027:
        await interaction.response.send_message(
            "❌ 請到指定簽到頻道使用此指令", ephemeral=True
        )
        return

    await interaction.response.defer()

    user_id = str(interaction.user.id)
    now = datetime.now(tz)
    today = now.date()

    c.execute(
        "SELECT last_checkin, checkin_total, checkin_streak, money FROM users WHERE user_id=?",
        (user_id,),
    )
    data = c.fetchone()

    # ❗ 今日已簽到
    if data and data[0] == str(today):

        tomorrow = datetime.combine(today + timedelta(days=1), datetime.min.time())
        tomorrow = tz.localize(tomorrow)

        remaining = tomorrow - now
        total_seconds = int(remaining.total_seconds())

        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60

        embed = discord.Embed(
            title="🌙 𝑴𝒐𝒐𝒏 𝑪𝒉𝒆𝒄𝒌𝒊𝒏", color=discord.Color.from_rgb(186, 85, 211)
        )

        embed.description = (
            "⏳ **今日已完成簽到**\n\n"
            "══════════════════════\n\n"
            "🌙 月神正在等待下一次相遇\n\n"
            f"⏰ **距離下次簽到**\n"
            f"```{hours} 小時 {minutes} 分鐘```\n"
            "══════════════════════"
        )

        embed.set_footer(text="✦ 明天再來接受月神的祝福吧 ✦")

        await interaction.followup.send(embed=embed)
        return

    # 🌸 節日活動
    today_str = str(today)
    event = CHECKIN_EVENTS.get(today_str)

    if event:

        reward = event["reward"]
        rarity = "event"
        blessing = event["message"]

    else:

        roll = random.randint(1, 100)

        if roll == 1:
            reward = 5000
            rarity = "myth"
            blessing = random.choice(MYTH_BLESSINGS)

        elif roll <= 5:
            reward = 2000
            rarity = "epic"
            blessing = random.choice(EPIC_BLESSINGS)

        elif roll <= 20:
            reward = 500
            rarity = "rare"
            blessing = random.choice(RARE_BLESSINGS)

        else:
            reward = 100
            rarity = "normal"
            blessing = random.choice(CHECKIN_BLESSINGS)

    if data:

        total = data[1] + 1

        if data[0] == str(today - timedelta(days=1)):
            streak = data[2] + 1
        else:
            streak = 1

        money = data[3] + reward

        c.execute(
            """
            UPDATE users
            SET last_checkin=?,
                checkin_total=?,
                checkin_streak=?,
                money=?
            WHERE user_id=?
            """,
            (str(today), total, streak, money, user_id),
        )

    else:

        total = 1
        streak = 1
        money = reward

        c.execute(
            """
            INSERT INTO users
            (user_id, money, checkin_total, checkin_streak, last_checkin)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, money, total, streak, str(today)),
        )

    conn.commit()

    # 🌙 Moon Checkin UI
    embed = discord.Embed(
        title="🌙 𝑴𝒐𝒐𝒏 𝑪𝒉𝒆𝒄𝒌𝒊𝒏",
        description=("✨ **星月的祝福再次降臨**\n" "歡迎再次踏入 **星月之境**。"),
        color=discord.Color.from_rgb(186, 85, 211),
    )

    # 🎁 今日獎勵
    if rarity == "event":

        theme = EVENT_THEMES[event["event"]]

        reward_box = (
            f"{theme['emoji']}══════════════{theme['emoji']}\n\n"
            f"## {theme['name']}\n\n"
            f"{blessing}\n\n"
            f" {NUNU_EMOJI} +{reward:,}\n\n"
            f"{theme['emoji']}══════════════{theme['emoji']}"
        )

        footer_text = theme["footer"]

        embed.color = discord.Color(theme["color"])

    elif rarity == "myth":

        reward_box = (
            "👑🌙══════════════🌙👑\n\n"
            f"{blessing}\n\n"
            "🌙 **月神降臨！**\n\n"
            f"{NUNU_EMOJI} +{reward:,}\n\n"
            "👑🌙══════════════🌙👑"
        )

        footer_text = "✦ 月神親自賜予了你祝福 ✦"

    elif rarity == "epic":

        reward_box = (
            "✨🌙══════════════🌙✨\n\n"
            f"{blessing}\n\n"
            "✨ **稀有獎勵！**\n\n"
            f"{NUNU_EMOJI} +{reward:,}\n\n"
            "✨🌙══════════════🌙✨"
        )

        footer_text = "✦ 星與月共同為你送上祝福 ✦"

    elif rarity == "rare":

        reward_box = (
            "🌟✨══════════════✨🌟\n\n"
            f"{blessing}\n\n"
            "🍀 **幸運降臨！**\n\n"
            f"{NUNU_EMOJI} +{reward:,}\n\n"
            "🌟✨══════════════✨🌟"
        )

        footer_text = "✦ 今晚的星空格外閃耀 ✦"

    else:

        reward_box = (
            "✨══════════════✨\n\n"
            f"{blessing}\n\n"
            f"{NUNU_EMOJI} +{reward:,}\n\n"
            "✨══════════════✨"
        )

        footer_text = "✦ 願星月永遠照耀著你 ✦"

    embed.add_field(name="🎁 今日獎勵", value=reward_box, inline=False)

    embed.add_field(name="🔥 連續簽到", value=f"```{streak} 天```", inline=True)

    embed.add_field(name="📅 累積簽到", value=f"```{total} 天```", inline=True)

    embed.set_footer(text=footer_text)

    await interaction.followup.send(embed=embed)


# 💰 錢包
@bot.tree.command(name="錢包")
async def wallet(interaction: discord.Interaction):

    user_id = str(interaction.user.id)

    # 🔒 頻道限制
    if interaction.channel.id != SHOP_CHANNEL:

        embed = discord.Embed(
            title="🛒 星月商會",
            description=("✨ 商會區域限定\n\n" f"請前往 <#{SHOP_CHANNEL}> 使用此指令"),
            color=discord.Color.gold(),
        )

        embed.add_field(
            name="📦 商會功能", value="錢包", inline=False
        )

        embed.set_footer(text="極曜月葵 ✦ 星月商會")
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    c.execute(
        "SELECT money, checkin_total, checkin_streak FROM users WHERE user_id=?",
        (user_id,),
    )

    data = c.fetchone()

    if data:
        money, total, streak = data
    else:
        money, total, streak = 0, 0, 0

    embed = discord.Embed(
        title="🌙 𝑳𝒖𝒏𝒂 𝑾𝒂𝒍𝒍𝒆𝒕",
        description="✨ 星月銀行帳戶資訊",
        color=discord.Color.from_rgb(186, 85, 211),
    )

    embed.add_field(name=f"{NUNU_EMOJI} 努努幣", value=f"```{money:,}```", inline=False)

    embed.add_field(name="📅 累積簽到", value=f"```{total:,} 天```", inline=True)

    embed.add_field(name="🔥 連續簽到", value=f"```{streak:,} 天```", inline=True)

    embed.set_footer(text="極曜月葵 ✦ 星月同行")

    await interaction.response.send_message(embed=embed)
    return


# 🏆 富豪排行榜
@bot.tree.command(name="富豪排行榜")
async def leaderboard(interaction: discord.Interaction):

    # 🔒 頻道限制
    if interaction.channel.id != INFO_CHANNEL:

        embed = discord.Embed(
            title="🌙 星月指令限制",
            description=(
                "📊 排行查詢僅能於指定區域使用\n\n" f"請前往 <#{INFO_CHANNEL}>"
            ),
            color=discord.Color.from_rgb(186, 85, 211),
        )

        embed.add_field(
            name="✨ 可使用功能",
            value="等級｜排行榜｜查詢",
            inline=False,
        )

        embed.set_footer(text="極曜月葵 ✦ 星月同行")

        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
        )
        return

    c.execute("""
        SELECT user_id, money
        FROM users
        ORDER BY money DESC
    """)

    ranking = c.fetchall()

    embed = discord.Embed(
        title="🏆 𝑳𝒖𝒏𝒂 𝑻𝒉𝒓𝒐𝒏𝒆",
        description="✨ 努努幣富豪排行榜 ✨",
        color=discord.Color.gold(),
    )

    medals = {
        1: "👑",
        2: "🥈",
        3: "🥉",
    }

    rank = 1

    for user_id, money in ranking:

        # 🚫 排除指定玩家
        if int(user_id) in EXCLUDED_USERS:
            continue

        member = interaction.guild.get_member(int(user_id))

        if member is None:
            continue

        icon = medals.get(rank, f"#{rank}")

        embed.add_field(
            name=f"{icon} {member.display_name}",
            value=f"{NUNU_EMOJI} `{money:,}`",
            inline=False,
        )

        rank += 1

        if rank > 10:
            break

    embed.set_footer(text="極曜月葵 ✦ 星月同行")

    await interaction.response.send_message(embed=embed)


# 🌟 聊天等級排行榜
@bot.tree.command(name="聊天等級排行榜")
async def level_leaderboard(interaction: discord.Interaction):

    # 🔒 頻道限制
    if interaction.channel.id != INFO_CHANNEL:

        embed = discord.Embed(
            title="🌙 星月指令限制",
            description=(
                "📊 排行查詢僅能於指定區域使用\n\n" f"請前往 <#{INFO_CHANNEL}>"
            ),
            color=discord.Color.from_rgb(186, 85, 211),
        )

        embed.add_field(
            name="✨ 可使用功能",
            value="等級｜排行榜｜查詢",
            inline=False,
        )

        embed.set_footer(text="極曜月葵 ✦ 星月同行")

        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
        )
        return

    c.execute("""
        SELECT user_id, level, exp
        FROM users
        ORDER BY level DESC, exp DESC
    """)

    ranking = c.fetchall()

    embed = discord.Embed(
        title="🏆 𝑳𝒖𝒏𝒂 𝑹𝒂𝒏𝒌𝒊𝒏𝒈",
        description="✨ 星月聊天等級排行榜 ✨",
        color=discord.Color.from_rgb(186, 85, 211),
    )

    medals = {
        1: "👑",
        2: "🥈",
        3: "🥉",
    }

    rank = 1

    for uid, level, exp in ranking:

        # 🚫 排除指定玩家
        if int(uid) in EXCLUDED_USERS:
            continue

        member = interaction.guild.get_member(int(uid))

        if member is None:
            continue

        icon = medals.get(rank, f"#{rank}")

        embed.add_field(
            name=f"{icon} {member.display_name}",
            value=(f"🌟 **Lv.{level}**\n" f"✨ XP：`{exp:,}`"),
            inline=False,
        )

        rank += 1

        if rank > 10:
            break

    embed.set_footer(text="極曜月葵 ✦ 星月同行")

    await interaction.response.send_message(embed=embed)


# 📈 等級
@bot.tree.command(name="等級")
async def level(interaction: discord.Interaction):

    # 🔒 頻道限制
    if interaction.channel.id != INFO_CHANNEL:

        embed = discord.Embed(
            title="🌙 星月指令限制",
            description=(
                "📊 等級查詢僅能於指定區域使用\n\n" f"請前往 <#{INFO_CHANNEL}>"
            ),
            color=discord.Color.from_rgb(186, 85, 211),
        )

        embed.add_field(name="✨ 可使用功能", value="等級｜排行榜｜查詢", inline=False)

        embed.set_footer(text="極曜月葵 ✦ 星月同行")

        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    user_id = str(interaction.user.id)

    c.execute(
        """
        SELECT level, exp
        FROM users
        WHERE user_id=?
    """,
        (user_id,),
    )

    result = c.fetchone()

    if not result:
        level = 1
        exp = 0
    else:
        level, exp = result

    next_exp = level * 100

    c.execute(
        """
        SELECT COUNT(*)
        FROM users
        WHERE level > ?
           OR (level = ? AND exp > ?)
    """,
        (level, level, exp),
    )

    rank = c.fetchone()[0] + 1

    percent = min(int((exp / next_exp) * 100), 100)

    bar_length = 10
    filled = int(percent / 10)

    progress_bar = "🟪" * filled + "⬜" * (bar_length - filled)

    embed = discord.Embed(
        title="🌙 𝑳𝒖𝒏𝒂 𝑷𝒓𝒐𝒇𝒊𝒍𝒆",
        description="✨ 星月旅人的成長紀錄",
        color=discord.Color.from_rgb(138, 43, 226),
    )

    embed.add_field(name="📈 等級", value=f"```Lv.{level}```", inline=True)

    embed.add_field(name="🏆 排名", value=f"```#{rank}```", inline=True)

    embed.add_field(
        name="✨ 經驗值",
        value=(f"{progress_bar}\n" f"`{exp:,} / {next_exp:,}`\n" f"完成度：{percent}%"),
        inline=False,
    )

    embed.set_footer(text="極曜月葵 ✦ 星月同行")

    await interaction.response.send_message(embed=embed)
    return


# 🎮 聊天經驗系統
@bot.event
async def on_message(message):

    if message.author.bot:
        return

    # ==========================
    # 📺 限定聊天頻道升等
    # ==========================

    if message.channel.id != EVENT_CHANNEL:
        await bot.process_commands(message)
        return

    user_id = str(message.author.id)

    c.execute(
        """
        INSERT OR IGNORE INTO users
        (user_id,money,exp,level)
        VALUES (?,0,0,1)
        """,
        (user_id,),
    )

    c.execute("SELECT exp, level FROM users WHERE user_id=?", (user_id,))

    data = c.fetchone()

    if not data:
        await bot.process_commands(message)
        return

    exp, level = data

    gain = random.randint(5, 10)
    exp += gain

    need_exp = level * 100
    level_up = False

    while exp >= need_exp:

        exp -= need_exp
        level += 1

        need_exp = level * 100
        level_up = True

    c.execute(
        """
        UPDATE users
        SET exp=?, level=?
        WHERE user_id=?
        """,
        (exp, level, user_id),
    )

    conn.commit()

    if level_up:

        channel = bot.get_channel(LEVEL_UP_CHANNEL)

        embed = discord.Embed(
            title="🌙 等級提升",
            description=(f"{message.author.mention}\n\n" f"✨ 已提升至 Lv.{level}"),
            color=discord.Color.from_rgb(186, 85, 211),
        )

        embed.set_footer(text="極曜月葵 ✦ 星月同行")

        if channel:
            await channel.send(embed=embed)

    await bot.process_commands(message)


# ⚙️ 管理員設定等級
@bot.tree.command(name="設定等級")
@app_commands.default_permissions(administrator=True)
@app_commands.rename(member="成員", level="等級")
async def set_level(
    interaction: discord.Interaction, member: discord.Member, level: int
):

    c.execute(
        "UPDATE users SET level=?, exp=0 WHERE user_id=?", (level, str(member.id))
    )
    conn.commit()

    await interaction.response.send_message(f"✅ 已將 {member.mention} 設為 Lv.{level}")


@bot.tree.command(name="設定歡迎頻道")
@app_commands.default_permissions(administrator=True)
@app_commands.rename(channel="頻道")
async def set_welcome_channel(
    interaction: discord.Interaction, channel: discord.TextChannel
):
    c.execute("REPLACE INTO settings VALUES ('welcome_channel', ?)", (str(channel.id),))
    conn.commit()
    await interaction.response.send_message(f"✅ 已設定：{channel.mention}")


@bot.tree.command(name="設定管理員頻道")
@app_commands.default_permissions(administrator=True)
@app_commands.rename(channel="頻道")
async def set_admin_channel(
    interaction: discord.Interaction, channel: discord.TextChannel
):
    c.execute("REPLACE INTO settings VALUES ('admin_channel', ?)", (str(channel.id),))
    conn.commit()
    await interaction.response.send_message(f"✅ 已設定：{channel.mention}")


# ==========================
# 🌙 每日簽到提醒
# ==========================


@tasks.loop(time=time(hour=23, minute=0, tzinfo=tz))
async def checkin_reminder():

    channel = bot.get_channel(EVENT_CHANNEL)

    if channel is None:
        return
    reminder = random.choice(CHECKIN_REMINDERS)

    role = f"<@&{LOTTERY_PING_ROLE}>"

    embed = discord.Embed(
        title="🌙 每日簽到提醒",
        description=(
            f"{reminder}\n\n"
            "━━━━━━━━━━━━━━━━━━\n\n"
            "⏰ 每日 **00:00** 重置\n"
            "🎁 記得前往每日簽到領取努努幣與祝福！\n\n"
            f"📍 簽到頻道：<#{CHECKIN_CHANNEL}>"
        ),
        color=discord.Color.purple(),
    )

    embed.add_field(
        name="🎁 每日獎勵",
        value=("• 每日努努幣\n" "• 連續簽到獎勵\n" "• 節日限定祝福"),
        inline=False,
    )

    embed.set_footer(text="Moon Bot v2｜每日提醒")

    await channel.send(
        content=role,
        embed=embed,
    )

# ==========================
# 🎂 生日系統（Birthday v2）
# ==========================


@tasks.loop(time=time(hour=8, minute=0, tzinfo=tz))
async def birthday_check():

    now = datetime.now(tz)
    today = now.strftime("%m-%d")
    today_str = now.strftime("%Y-%m-%d")

    # ==========================
    # 🔒 防止重複執行
    # ==========================

    c.execute("""
        SELECT value
        FROM settings
        WHERE key = 'last_birthday'
        """)

    data = c.fetchone()

    if data and data["value"] == today_str:
        return

    c.execute(
        """
        REPLACE INTO settings(key, value)
        VALUES('last_birthday', ?)
        """,
        (today_str,),
    )

    conn.commit()

    # ==========================
    # 🎂 今日壽星
    # ==========================

    c.execute(
        """
        SELECT
            user_id,
            birth_year
        FROM users
        WHERE birthday = ?
        ORDER BY birthday
        """,
        (today,),
    )

    birthday_users = c.fetchall()

    # ==========================
    # 📢 公告頻道
    # ==========================

    birthday_channel = bot.get_channel(BIRTHDAY_CHANNEL)

    # ==========================
    # 👑 管理員頻道
    # ==========================

    admin_channel = bot.get_channel(BIRTHDAY_ADMIN_CHANNEL)

    if birthday_users:

        # ==========================
        # 📋 準備公告資料
        # ==========================

        birthday_members = []

        total_reward = 0
        normal_count = 0
        rare_count = 0
        myth_count = 0

        # ==========================
        # 🎁 發送生日獎勵
        # ==========================

        for row in birthday_users:

            user_id = row["user_id"]
            birth_year = row["birth_year"]

            member = bot.get_user(int(user_id))

            if member is None:
                try:
                    member = await bot.fetch_user(int(user_id))
                except Exception:
                    continue

            # ==========================
            # 🎲 抽取生日獎勵
            # ==========================

            roll = random.random()

            if roll < 0.70:

                reward = 1000
                reward_text = "✨ 星月祝福"
                normal_count += 1

            elif roll < 0.95:

                reward = 2000
                reward_text = "🌟 閃耀祝福"
                rare_count += 1

            else:

                reward = 5000
                reward_text = "💎 極光降臨"
                myth_count += 1

            # ==========================
            # 💰 發放獎勵
            # ==========================

            c.execute(
                """
                UPDATE users
                SET money = money + ?
                WHERE user_id = ?
                """,
                (
                    reward,
                    user_id,
                ),
            )

            total_reward += reward

            # ==========================
            # 🎂 年齡
            # ==========================

            age_text = ""

            if birth_year:

                age = now.year - birth_year
                age_text = f"（{age}歲）"

            # ==========================
            # 📋 公告資料
            # ==========================

            birthday_members.append(
                {
                    "mention": member.mention,
                    "name": member.display_name,
                    "age": age_text,
                    "reward": reward,
                    "reward_text": reward_text,
                }
            )

        conn.commit()
        # ==========================
        # 🎂 今日壽星公告
        # ==========================

        if birthday_channel:

            description = ""

            for member in birthday_members:
                description += f"🎉 {member['mention']} {member['age']}\n"

            description += (
                "\n寶貝，生日快樂<a:heart:1290244622228000831>\n"
                "專屬妳的生日小禮物來啦！🎁\n"
                "生日合照兌換機會 ×1，讓喜歡的崽崽陪妳留下生日紀念📸✨\n"
                "⏰ 僅限今日、明日可兌換，記得把握時間喲！\n\n"
                "請將「妳的人設圖＋想邀請陪妳過生日的崽崽名字」傳給管理員菜菜和管理員小E💌\n\n"
                "這兩位其中一個\n"
                "<a:emoji_36:1508579789219561632>\n"
                "<@873202145367846942>\n"
                "<@844778614268100638>\n\n"
                "祝妳生日快樂，願妳被愛包圍，每個心願都慢慢實現🎂💕"
            )

            embed = discord.Embed(
                title="🎂 今日壽星",
                description=description,
                color=discord.Color.from_rgb(255, 105, 180),
            )

            # 保留原本的生日努努幣獎勵統計
            gift_text = ""

            if normal_count:
                gift_text += f"✨ 星月祝福 × {normal_count}\n"

            if rare_count:
                gift_text += f"🌟 閃耀祝福 × {rare_count}\n"

            if myth_count:
                gift_text += f"💎 極光降臨 × {myth_count}\n"

            gift_text += f"\n💰 今日共發放 **{total_reward:,} 努努幣**"

            embed.add_field(
                name="🎁 已發送生日禮物｜努努幣",
                value=gift_text,
                inline=False,
            )

            embed.set_footer(text="Moon Bot v2｜Birthday System")

            await birthday_channel.send(embed=embed)
    # ==========================
    # ⏰ 明日壽星提醒
    # ==========================

    tomorrow = (now + timedelta(days=1)).strftime("%m-%d")

    c.execute(
        """
        SELECT
            user_id,
            birth_year
        FROM users
        WHERE birthday = ?
        ORDER BY birthday
        """,
        (tomorrow,),
    )

    tomorrow_users = c.fetchall()

    if admin_channel and tomorrow_users:

        guild = bot.get_guild(GUILD_ID)

        if guild is not None:

            reminder_text = ""
            count = 0

            for row in tomorrow_users:

                member = guild.get_member(int(row["user_id"]))

                if member is None:
                    try:
                        member = await guild.fetch_member(int(row["user_id"]))
                    except Exception:
                        continue

                reminder_text += f"🎂 {member.mention}\n"
                count += 1

            if count:

                reminder = discord.Embed(
                    title="📅 明日壽星提醒",
                    description=(
                        f"{reminder_text}"
                        "\n━━━━━━━━━━━━━━━━━━\n\n"
                        "✨ 請記得提前送上生日祝福！"
                    ),
                    color=discord.Color.gold(),
                )

                reminder.set_footer(text=f"Moon Bot v2｜共 {count} 位壽星")

                await admin_channel.send(embed=reminder)


# ==========================
# 🧪 測試生日公告（不發放努努幣）
# ==========================


@bot.tree.command(name="測試生日公告", description="預覽生日當天公告文案，不會發放努努幣")
async def test_birthday_announcement(interaction: discord.Interaction):

    # 🔒 僅限指定測試人員
    if interaction.user.id != 770690137310494760:
        await interaction.response.send_message(
            "❌ 只有指定測試人員可以使用此指令。",
            ephemeral=True,
        )
        return

    # 📍 僅限指定測試頻道
    if interaction.channel_id != 1510930723924611163:
        await interaction.response.send_message(
            "❌ 請到指定的生日公告測試頻道使用此指令。",
            ephemeral=True,
        )
        return

    # 🧪 使用測試人員作為示範壽星，不查詢或修改生日資料
    description = (
        "🎉 <@770690137310494760>\n"
        "\n寶貝，生日快樂<a:heart:1290244622228000831>\n"
        "專屬妳的生日小禮物來啦！🎁\n"
        "生日合照兌換機會 ×1，讓喜歡的崽崽陪妳留下生日紀念📸✨\n"
        "⏰ 僅限今日、明日可兌換，記得把握時間喲！\n\n"
        "請將「妳的人設圖＋想邀請陪妳過生日的崽崽名字」傳給管理員菜菜和管理員小E💌\n\n"
        "這兩位其中一個\n"
        "<a:emoji_36:1508579789219561632>\n"
        "<@873202145367846942>\n"
        "<@844778614268100638>\n\n"
        "祝妳生日快樂，願妳被愛包圍，每個心願都慢慢實現🎂💕"
    )

    embed = discord.Embed(
        title="🎂 今日壽星｜測試預覽",
        description=description,
        color=discord.Color.from_rgb(255, 105, 180),
    )

    embed.add_field(
        name="🎁 生日努努幣獎勵（測試模式）",
        value="🧪 這是測試公告，不會發放努努幣，也不會修改生日紀錄。\n正式公告會照常顯示實際發放的努努幣統計。",
        inline=False,
    )
    embed.set_footer(text="Moon Bot v2｜生日公告測試｜未發放努努幣")

    await interaction.response.send_message(
        embed=embed,
        allowed_mentions=discord.AllowedMentions.none(),
    )


# ==========================
# 🌙 抽獎背景檢查
# ==========================


async def finish_lottery(message_id):

    c.execute(
        """
        SELECT channel_id, host_id, prize_type, prize_value, message, winner_count, end_time
        FROM lotteries
        WHERE message_id=? AND status='running'
        """,
        (str(message_id),),
    )

    lottery = c.fetchone()

    if not lottery:
        return False

    (channel_id, host_id, prize_type, prize_value, custom_message, winner_count, end_time) = lottery
    end_time = datetime.fromisoformat(end_time)

    # 先鎖定本場抽獎，避免背景檢查與管理員手動結束同時開獎。
    c.execute(
        "UPDATE lotteries SET status='processing' WHERE message_id=? AND status='running'",
        (str(message_id),),
    )
    if c.rowcount != 1:
        conn.commit()
        return False
    conn.commit()

    c.execute(
        "SELECT user_id FROM lottery_entries WHERE message_id=?",
        (str(message_id),),
    )
    rows = c.fetchall()

    winner_ids = []

    if prize_type == "paid":
        # 先隨機排列所有參加者；餘額不足者淘汰，接著自動遞補下一位。
        c.execute(
            "SELECT entry_fee FROM lotteries WHERE message_id=?",
            (str(message_id),),
        )
        fee_row = c.fetchone()
        entry_fee = int(fee_row[0] or 0) if fee_row else 0
        candidates = [str(row[0]) for row in rows]
        random.shuffle(candidates)

        for candidate_id in candidates:
            if len(winner_ids) >= winner_count:
                break

            ensure_user(candidate_id)
            # 條件式扣款，避免餘額檢查後又被其他指令花掉而產生負數。
            c.execute(
                "UPDATE users SET money = money - ? WHERE user_id = ? AND money >= ?",
                (entry_fee, candidate_id, entry_fee),
            )
            if c.rowcount == 1:
                conn.commit()
                winner_ids.append(candidate_id)
            else:
                conn.commit()

    else:
        if len(rows) == 0:
            winner_ids = []
        elif len(rows) <= winner_count:
            winner_ids = [str(row[0]) for row in rows]
        else:
            winner_ids = [str(row[0]) for row in random.sample(rows, winner_count)]

    winner_mentions = []

    for winner_id in winner_ids:
        winner_id = str(winner_id)
        winner_mentions.append(f"<@{winner_id}>")

        if prize_type == "money":
            add_money(winner_id, int(prize_value))

        await send_lottery_dm(
            winner_id, host_id, prize_type, prize_value, custom_message,
            entry_fee if prize_type == "paid" else None,
        )

    # 先標記結束，避免背景檢查與手動結束重複開獎
    c.execute(
        "UPDATE lotteries SET status='ended' WHERE message_id=? AND status='processing'",
        (str(message_id),),
    )
    conn.commit()

    channel = bot.get_channel(int(channel_id))
    if channel is None:
        return True

    try:
        message = await channel.fetch_message(int(message_id))
    except (discord.NotFound, discord.Forbidden):
        return True

    if prize_type == "money":
        prize_text = f"💰 努努幣 {int(prize_value):,}"
    elif prize_type == "paid":
        c.execute("SELECT entry_fee FROM lotteries WHERE message_id=?", (str(message_id),))
        fee_row = c.fetchone()
        entry_fee = int(fee_row[0] or 0) if fee_row else 0
        prize_text = f"💸 {prize_value}（中獎者扣除 {entry_fee:,} 努努幣）"
    elif prize_type == "image":
        prize_text = "🎨 隨機風格人設圖"
    elif prize_type == "couple":
        prize_text = "💕 與喜愛角色合照"
    else:
        prize_text = f"📝 {prize_value}"

    timestamp = int(end_time.timestamp())

    embed = discord.Embed(title="🎉 Moon Bot 抽獎", color=0xF1C40F)
    embed.add_field(name="🎁 獎品", value=prize_text, inline=False)
    embed.add_field(name="👥 中獎人數", value=f"{len(winner_ids)} 人", inline=True)
    embed.add_field(name="👤 主辦人", value=f"<@{host_id}>", inline=True)
    embed.add_field(name="⏰ 抽獎截止", value=f"<t:{timestamp}:F>", inline=False)
    if winner_mentions:
        winner_result_text = "\n".join(winner_mentions)
    elif prize_type == "paid" and rows:
        winner_result_text = "📭 沒有符合餘額資格的中獎者"
    else:
        winner_result_text = "📭 本次抽獎無人參加"

    embed.add_field(
        name="🏆 中獎者",
        value=winner_result_text,
        inline=False,
    )
    embed.add_field(name="📌 狀態", value="🔴 已結束", inline=False)
    embed.set_footer(text="🎉 本次抽獎已結束，感謝大家參與！")

    ended_view = LotteryView()
    c.execute("SELECT COUNT(*) FROM lottery_entries WHERE message_id=?", (str(message_id),))
    total = c.fetchone()[0]
    ended_view.children[0].label = f"🎉 參加抽獎（{total}）"
    ended_view.children[0].disabled = True
    # 查看名單保留可使用；結束抽獎按鈕鎖定
    for child in ended_view.children:
        if getattr(child, "custom_id", None) == "lottery_manual_end":
            child.disabled = True

    await message.edit(embed=embed, view=ended_view)
    return True


# ==========================
# 🌙 抽獎背景檢查
# ==========================

@tasks.loop(seconds=10)
async def lottery_checker():

    now = datetime.now()

    c.execute(
        "SELECT message_id, end_time FROM lotteries WHERE status='running'"
    )

    lotteries = c.fetchall()

    for message_id, end_time in lotteries:
        if datetime.fromisoformat(end_time) <= now:
            await finish_lottery(str(message_id))


# ==========================
# 🌙 抽獎中獎通知
# ==========================


async def send_lottery_dm(
    user_id,
    host_id,
    prize_type,
    prize_value,
    custom_message=None,
    entry_fee=None,
):

    try:

        user = await bot.fetch_user(int(user_id))

        embed = discord.Embed(
            title="🌙 Moon Bot｜抽獎通知",
            description="🎉 恭喜你在本次抽獎中幸運中獎！",
            color=0xF1C40F,
        )

        # -------------------------
        # 💰 努努幣
        # -------------------------

        if prize_type == "money":

            embed.add_field(
                name="🎁 獎品",
                value=f"💰 努努幣 {int(prize_value):,}",
                inline=False,
            )

            embed.description += (
                "\n\n━━━━━━━━━━━━━━━━━━\n\n"
                "Moon Bot 已自動將獎勵發放至你的帳戶。\n\n"
                "可使用 `/錢包` 查看目前餘額。"
            )

        # -------------------------
        # 💸 努努幣付費抽獎
        # -------------------------

        elif prize_type == "paid":

            embed.add_field(name="🎁 抽獎名稱", value=prize_value, inline=False)
            fee_text = f"{int(entry_fee):,}" if entry_fee is not None else "設定金額"
            embed.description += (
                "\n\n━━━━━━━━━━━━━━━━━━\n\n"
                f"本次中獎已確認，機器人已扣除 {fee_text} 努努幣。"
            )

        # -------------------------
        # 🎨 人設圖
        # -------------------------

        elif prize_type == "image":

            embed.add_field(
                name="🎁 獎品",
                value="🎨 隨機風格人設圖",
                inline=False,
            )

            embed.add_field(
                name="👤 主辦人",
                value=f"<@{host_id}>",
                inline=False,
            )

            embed.description += (
                "\n\n━━━━━━━━━━━━━━━━━━\n\n"
                "請私訊主辦人，並提供你的人設圖照片。\n\n"
                "主辦人將協助製作本次抽獎獎品。"
            )

        # -------------------------
        # 💕 合照
        # -------------------------

        elif prize_type == "couple":

            embed.add_field(
                name="🎁 獎品",
                value="💕 與喜愛角色合照",
                inline=False,
            )

            embed.add_field(
                name="👤 主辦人",
                value=f"<@{host_id}>",
                inline=False,
            )

            embed.description += (
                "\n\n━━━━━━━━━━━━━━━━━━\n\n"
                "請私訊主辦人，並提供：\n\n"
                "📸 你的人設圖照片\n"
                "💖 想要合照的角色名稱\n\n"
                "💌 溫馨提醒 💌\n"
                "📌 在任何公開平台發布與角色相關的圖片或影片時，請加上浮水印。\n"
                "📌 若需發布影片，請先私訊角色創作者確認內容，經創作者同意後再公開發布。\n"
                "📌 若不知道如何製作浮水印，可請管理員協助處理。"
            )

        # -------------------------
        # 📝 自訂
        # -------------------------

        elif prize_type == "custom":

            embed.add_field(
                name="🎁 獎品",
                value=prize_value,
                inline=False,
            )

            embed.add_field(
                name="👤 主辦人",
                value=f"<@{host_id}>",
                inline=False,
            )

            if custom_message:

                embed.description += (
                    "\n\n━━━━━━━━━━━━━━━━━━\n\n"
                    f"{custom_message}\n\n"
                    "💌 溫馨提醒 💌\n"
                    "📌 在任何公開平台發布與角色相關的圖片或影片時，請加上浮水印。\n"
                    "📌 若需發布影片，請先私訊角色創作者確認內容，經創作者同意後再公開發布。\n"
                    "📌 若不知道如何製作浮水印，可請管理員協助處理。"
                )

            else:

                embed.description += (
                    "\n\n━━━━━━━━━━━━━━━━━━\n\n"
                    "請私訊主辦人領取本次抽獎獎品。\n\n"
                    "💌 溫馨提醒 💌\n"
                    "📌 在任何公開平台發布與角色相關的圖片或影片時，請加上浮水印。\n"
                    "📌 若需發布影片，請先私訊角色創作者確認內容，經創作者同意後再公開發布。\n"
                    "📌 若不知道如何製作浮水印，可請管理員協助處理。"
                )

        embed.set_footer(text="🌙 本訊息由 Moon Bot 自動發送")

        await user.send(embed=embed)

    except discord.Forbidden:
        print(f"⚠️ 無法私訊 {user_id}，對方已關閉私訊。")

    except Exception as e:
        print(f"⚠️ 發送抽獎私訊失敗：{e}")


# ==========================================
# 🌙 成員離開紀錄（只發送 Discord 頻道訊息）
# ==========================================


@bot.event
async def on_member_remove(member):
    """成員離開時，在指定頻道記錄自行離開或可確認的管理員踢出。"""
    channel_id = 1504831006090465320
    channel = bot.get_channel(channel_id)

    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            print(f"⚠️ 無法取得成員離開紀錄頻道：{e}")
            return

    if not isinstance(channel, discord.TextChannel):
        print("⚠️ 成員離開紀錄頻道不是文字頻道。")
        return

    kick_entry = None
    audit_log_available = True

    # 稽核紀錄可能稍有延遲，短暫重試；只有比對到近期且目標相同的紀錄才判定為踢出。
    for attempt in range(3):
        try:
            now = discord.utils.utcnow()
            async for entry in member.guild.audit_logs(
                limit=10, action=discord.AuditLogAction.kick
            ):
                target = entry.target
                age = (now - entry.created_at).total_seconds()
                if (
                    target is not None
                    and target.id == member.id
                    and 0 <= age <= 15
                ):
                    kick_entry = entry
                    break

            if kick_entry is not None:
                break

        except discord.Forbidden:
            audit_log_available = False
            break
        except discord.HTTPException as e:
            print(f"⚠️ 讀取成員離開稽核紀錄失敗：{e}")
            audit_log_available = False
            break

        if attempt < 2:
            await asyncio.sleep(1)

    leave_time = datetime.now(tz)
    weekday_names = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    leave_time_text = (
        f"{leave_time.year} 年 {leave_time.month} 月 {leave_time.day} 日 "
        f"{weekday_names[leave_time.weekday()]} "
        f"{leave_time.strftime('%H:%M')}"
    )
    embed = discord.Embed(
        title="🌙 成員離開紀錄",
        color=0xC77DFF,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(
        name="👤 成員",
        value=discord.utils.escape_markdown(member.display_name),
        inline=False,
    )
    embed.add_field(name="🕒 離開時間", value=leave_time_text, inline=False)

    if kick_entry is not None:
        embed.add_field(name="📌 離開方式", value="被管理員踢出", inline=True)
        if kick_entry.user is not None:
            executor_member = member.guild.get_member(kick_entry.user.id)
            if executor_member is not None:
                executor_display_name = executor_member.display_name
            else:
                executor_display_name = getattr(kick_entry.user, "global_name", None) or kick_entry.user.name
            executor_name = discord.utils.escape_markdown(executor_display_name)
            embed.add_field(
                name="🛡️ 執行者",
                value=executor_name,
                inline=False,
            )
    elif audit_log_available:
        embed.add_field(name="📌 離開方式", value="自行離開", inline=True)
    else:
        embed.add_field(name="📌 離開方式", value="無法確認（無法讀取稽核紀錄）", inline=True)

    embed.set_footer(text="Moon Bot v2｜成員離開紀錄")

    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException) as e:
        print(f"⚠️ 發送成員離開紀錄失敗：{e}")


# ==========================================
# # 🌸 歡迎系統 #
# ==========================================


@bot.event
async def on_member_join(member):

    # ==========================
    # 自動給予新人成員身分組
    # ==========================

    role = member.guild.get_role(1505110931300941844)

    if role is not None:
        await member.add_roles(role, reason="新成員自動加入")

    # 取得歡迎頻道
    c.execute("""
        SELECT value
        FROM settings
        WHERE key='welcome_channel'
    """)

    data = c.fetchone()

    if not data:
        return

    channel = bot.get_channel(int(data[0]))

    if channel is None:
        return

    # ==========================
    # Welcome Card
    # ==========================

    card = await create_welcome_card(member)

    # ==========================
    # 歡迎 Embed
    # ==========================

    embed = discord.Embed(title="🌙 歡迎加入極曜月葵", color=discord.Color.dark_grey())

    embed.description = f"""
歡迎 {member.mention} 寶寶加入我們𖤐⋆₊˚ 𝒳 ⋆ 𝒳 ⋆ 𝒳 ⋆ 𝒳 極 曜 月 葵 ˚₊⋆𖤐

很開心你來到這個小小的粉絲交流空間！<a:emoji_32:1508529055832739911>

<a:emoji_1:1506013957905846372> 請 {member.mention} 寶寶至 <#1506198162724094074>

提供我們需要的截圖。

我們進行審核通過後，
會再修改身分組唷<a:emoji_2:1506043914115879014>
"""

    embed.set_footer(text="極曜月葵 ✦ Welcome")

    # 先送文字（灰底）
    await channel.send(embed=embed)

    # 再送 Welcome Card
    await channel.send(file=card)


# ==========================
# 📅 生日登記
# ==========================


@bot.tree.command(name="生日登記", description="登記你的生日")
@app_commands.rename(month="月份", day="日期", year="出生年")
@app_commands.describe(
    month="生日月份",
    day="生日日期",
    year="出生年（選填）",
)
async def set_birthday(
    interaction: discord.Interaction,
    month: int,
    day: int,
    year: int = None,
):

    user_id = str(interaction.user.id)

    # ==========================
    # 📅 日期驗證
    # ==========================

    try:
        datetime(2000, month, day)
    except ValueError:
        await interaction.response.send_message(
            "❌ 生日日期錯誤，請重新確認。",
            ephemeral=True,
        )
        return

    # ==========================
    # 🔒 是否已登記
    # ==========================

    c.execute(
        """
        SELECT birthday
        FROM users
        WHERE user_id = ?
        """,
        (user_id,),
    )

    data = c.fetchone()

    if data and data["birthday"]:

        await interaction.response.send_message(
            "❌ 你已經完成生日登記。\n\n" "如需修改生日資料，請聯絡管理員協助處理。",
            ephemeral=True,
        )
        return

    # ==========================
    # 🎂 更新生日資料
    # ==========================

    birthday = f"{month:02d}-{day:02d}"

    c.execute(
        """
        UPDATE users
        SET birthday = ?, birth_year = ?
        WHERE user_id = ?
        """,
        (
            birthday,
            year,
            user_id,
        ),
    )

    conn.commit()

    # ==========================
    # 📝 登記紀錄
    # ==========================

    log_channel = bot.get_channel(BIRTHDAY_LOG_CHANNEL)

    if log_channel:

        embed = discord.Embed(
            title="🎂 生日登記",
            color=discord.Color.pink(),
            timestamp=datetime.now(tz),
        )

        embed.add_field(
            name="👤 使用者",
            value=interaction.user.mention,
            inline=False,
        )

        embed.add_field(
            name="📅 生日",
            value=f"{month:02d} / {day:02d}",
            inline=True,
        )

        embed.add_field(
            name="🎈 出生年",
            value=str(year) if year else "未填寫",
            inline=True,
        )

        embed.set_footer(text="Moon Bot v2｜生日系統")

        await log_channel.send(embed=embed)

    # ==========================
    # ✅ 完成
    # ==========================

    await interaction.response.send_message(
        "✅ 生日登記成功！",
        ephemeral=True,
    )


# ==========================
# 📅 生日修改
# ==========================


@bot.tree.command(name="生日修改", description="修改玩家生日")
@app_commands.rename(
    member="玩家",
    month="月份",
    day="日期",
    year="出生年",
)
@app_commands.describe(
    member="要修改生日的玩家",
    month="生日月份",
    day="生日日期",
    year="出生年（選填）",
)
async def edit_birthday(
    interaction: discord.Interaction,
    member: discord.Member,
    month: int,
    day: int,
    year: int = None,
):

    # ==========================
    # 👑 管理員限制
    # ==========================

    if interaction.user.id not in BOT_ADMINS:

        await interaction.response.send_message(
            "❌ 只有管理員可以使用此指令。",
            ephemeral=True,
        )
        return

    # ==========================
    # 📍 頻道限制
    # ==========================

    if interaction.channel.id != BIRTHDAY_ADMIN_CHANNEL:

        await interaction.response.send_message(
            f"❌ 請前往 <#{BIRTHDAY_ADMIN_CHANNEL}> 使用此指令。",
            ephemeral=True,
        )
        return

    # ==========================
    # 📅 日期驗證
    # ==========================

    try:
        datetime(2000, month, day)
    except ValueError:

        await interaction.response.send_message(
            "❌ 日期格式錯誤。",
            ephemeral=True,
        )
        return

    user_id = str(member.id)
    ensure_user(user_id)

    # ==========================
    # 🔍 取得舊資料
    # ==========================

    c.execute(
        """
        SELECT birthday, birth_year
        FROM users
        WHERE user_id = ?
        """,
        (user_id,),
    )

    data = c.fetchone()

    if not data or not data["birthday"]:

        await interaction.response.send_message(
            "❌ 該玩家尚未登記生日。",
            ephemeral=True,
        )
        return

    old_birthday = data["birthday"]
    old_year = data["birth_year"]

    new_birthday = f"{month:02d}-{day:02d}"

    # ==========================
    # 📋 資料相同
    # ==========================

    if old_birthday == new_birthday and old_year == year:

        await interaction.response.send_message(
            "⚠️ 新資料與目前生日資料相同，未進行修改。",
            ephemeral=True,
        )
        return

    # ==========================
    # 💾 更新資料
    # ==========================

    c.execute(
        """
        UPDATE users
        SET birthday = ?, birth_year = ?
        WHERE user_id = ?
        """,
        (
            new_birthday,
            year,
            user_id,
        ),
    )

    conn.commit()

    # ==========================
    # 📝 修改紀錄
    # ==========================

    log_channel = bot.get_channel(BIRTHDAY_LOG_CHANNEL)

    if log_channel:

        embed = discord.Embed(
            title="✏️ 生日資料修改",
            color=discord.Color.orange(),
            timestamp=datetime.now(tz),
        )

        embed.add_field(
            name="👤 玩家",
            value=member.mention,
            inline=False,
        )

        embed.add_field(
            name="👑 管理員",
            value=interaction.user.mention,
            inline=False,
        )

        old_text = old_birthday.replace("-", " / ")
        if old_year:
            old_text += f"\n🎈 {old_year}"

        new_text = new_birthday.replace("-", " / ")
        if year:
            new_text += f"\n🎈 {year}"
        else:
            new_text += "\n🎈 未填寫"
        embed.add_field(
            name="📅 舊資料",
            value=old_text,
            inline=True,
        )

        embed.add_field(
            name="📅 新資料",
            value=new_text,
            inline=True,
        )

        embed.set_footer(text="Moon Bot v2｜生日系統")

        await log_channel.send(embed=embed)

    # ==========================
    # ✅ 完成
    # ==========================

    await interaction.response.send_message(
        f"✅ 已成功修改 **{member.display_name}** 的生日資料。",
        ephemeral=True,
    )


# ==========================
# 📅 生日查詢
# ==========================


@bot.tree.command(name="生日查詢", description="查看所有已登記生日")
async def check_birthday(interaction: discord.Interaction):

    # ==========================
    # 👑 管理員限制
    # ==========================

    if interaction.user.id not in BOT_ADMINS:

        await interaction.response.send_message(
            "❌ 只有管理員可以使用此指令。",
            ephemeral=True,
        )
        return

    # ==========================
    # 📍 頻道限制
    # ==========================

    if interaction.channel.id != BIRTHDAY_ADMIN_CHANNEL:

        await interaction.response.send_message(
            f"❌ 請前往 <#{BIRTHDAY_ADMIN_CHANNEL}> 使用此指令。",
            ephemeral=True,
        )
        return

    # ==========================
    # 📋 查詢生日
    # ==========================

    c.execute("""
        SELECT user_id, birthday, birth_year
        FROM users
        WHERE birthday IS NOT NULL
        ORDER BY birthday
        """)

    users = c.fetchall()

    if not users:

        await interaction.response.send_message(
            "📭 目前沒有任何生日資料。",
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title="🎂 已登記生日",
        color=discord.Color.pink(),
    )

    text = ""

    for row in users:

        user = interaction.guild.get_member(int(row["user_id"]))

        if user is None:
            continue

        birthday = row["birthday"].replace("-", " / ")

        if row["birth_year"]:

            birthday += f"（{row['birth_year']}）"

        text += f"🌸 {user.display_name}\n📅 {birthday}\n\n"

    embed.description = text

    embed.set_footer(text=f"共 {len(users)} 位玩家")

    await interaction.response.send_message(embed=embed)


# ==========================
# 📅 本月壽星
# ==========================


@bot.tree.command(name="本月壽星", description="查看本月壽星")
async def birthday_list(interaction: discord.Interaction):

    # ==========================
    # 👑 管理員限制
    # ==========================

    if interaction.user.id not in BOT_ADMINS:

        await interaction.response.send_message(
            "❌ 只有管理員可以使用此指令。",
            ephemeral=True,
        )
        return

    # ==========================
    # 📍 頻道限制
    # ==========================

    if interaction.channel.id != BIRTHDAY_ADMIN_CHANNEL:

        await interaction.response.send_message(
            f"❌ 請前往 <#{BIRTHDAY_ADMIN_CHANNEL}> 使用此指令。",
            ephemeral=True,
        )
        return

    now = datetime.now(tz)
    month = now.strftime("%m")

    c.execute(
        """
        SELECT user_id, birthday, birth_year
        FROM users
        WHERE birthday LIKE ?
        ORDER BY birthday
        """,
        (f"{month}-%",),
    )

    users = c.fetchall()

    if not users:

        await interaction.response.send_message(
            "📭 本月沒有壽星。",
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title=f"🎂 {int(month)} 月壽星",
        color=discord.Color.pink(),
    )

    text = ""

    count = 0

    for row in users:

        member = interaction.guild.get_member(int(row["user_id"]))

        if member is None:
            continue

        birthday = row["birthday"].replace("-", " / ")

        if row["birth_year"]:
            birthday += f"（{row['birth_year']}）"

        text += f"🌸 **{member.display_name}**\n" f"📅 {birthday}\n\n"

        count += 1

    if not text:

        await interaction.response.send_message(
            "📭 本月沒有壽星。",
            ephemeral=True,
        )
        return

    embed.description = text

    embed.set_footer(text=f"本月共 {count} 位壽星｜Moon Bot v2")

    await interaction.response.send_message(embed=embed)


# 💼 打工
@bot.tree.command(name="打工")
async def work(interaction: discord.Interaction):

    # 🔒 頻道限制
    if interaction.channel.id != WORK_CHANNEL:

        embed = discord.Embed(
            title="💼 星月委託中心",
            description=f"請前往 <#{WORK_CHANNEL}> 接取委託任務",
            color=discord.Color.green(),
        )

        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    user_id = str(interaction.user.id)
    ensure_user(user_id)

    # 👤 建立資料
    c.execute(
        """
        INSERT OR IGNORE INTO users
        (user_id,money,exp,level)
        VALUES (?,0,0,1)
        """,
        (user_id,),
    )
    conn.commit()

    # ⏳ 冷卻
    c.execute("SELECT last_work,money FROM users WHERE user_id=?", (user_id,))

    data = c.fetchone()

    last_work = data[0]
    money = data[1]

    if last_work:

        last_time = datetime.fromisoformat(last_work)

        remain = timedelta(hours=1) - (datetime.now(tz) - last_time)

        if remain.total_seconds() > 0:

            minutes = int(remain.total_seconds() // 60)
            seconds = int(remain.total_seconds() % 60)

            embed = discord.Embed(
                title="⏳ 星月委託冷卻中",
                description=f"剩餘時間：{minutes}分 {seconds}秒",
                color=discord.Color.orange(),
            )

            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

    # 📜 工作列表
    jobs = [
        ("整理月神圖書館", 800, 1300),
        ("護送星月商隊", 1000, 1600),
        ("照顧月光花園", 700, 1200),
        ("清理古代遺跡", 1200, 1900),
        ("協助魔法研究", 1300, 2200),
        ("採集月光礦石", 900, 1500),
        ("巡邏星空城區", 1000, 1700),
    ]

    job_name, low, high = random.choice(jobs)

    # 🎲 事件
    roll = random.randint(1, 100)

    if roll <= 5:

        reward = random.randint(low, high) * 3

        title = "🌟 月神眷顧"
        desc = "獲得三倍報酬"
        event_type = "success"

    elif roll <= 75:

        reward = random.randint(low, high)

        title = "✨ 委託成功"
        desc = "順利完成任務"
        event_type = "success"

    elif roll <= 90:

        reward = int(random.randint(low, high) * 0.5)

        title = "⚠️ 工作失誤"
        desc = "只獲得部分報酬"
        event_type = "success"

    elif roll <= 97:

        reward = random.randint(100, 500)

        title = "💸 工作意外"
        desc = "損壞設備需要賠償"
        event_type = "loss"

    else:

        reward = random.randint(500, 1500)
        reward = random.randint(1500, 3000)
        title = "☠️ 災難事件"
        desc = "任務失敗造成重大損失"
        event_type = "loss"

    # 💰 結算
    if event_type == "success":
        money += reward
    else:
        money = max(0, money - reward)

    # 💾 更新
    c.execute(
        """
        UPDATE users
        SET money=?,
            last_work=?
        WHERE user_id=?
        """,
        (money, datetime.now(tz).isoformat(), user_id),
    )

    conn.commit()

    # 🌙 Embed
    embed = discord.Embed(
        title="🌙 𝑴𝒐𝒐𝒏 𝑾𝒐𝒓𝒌",
        description=desc,
        color=discord.Color.from_rgb(186, 85, 211),
    )

    embed.add_field(name="📜 委託內容", value=f"```{job_name}```", inline=False)

    embed.add_field(name="✨ 事件結果", value=f"```{title}```", inline=False)

    if event_type == "success":

        embed.add_field(
            name="🎁 本次收入", value=f"{NUNU_EMOJI} `{reward:,}`", inline=True
        )

    else:

        embed.add_field(
            name="💸 本次損失", value=f"{NUNU_EMOJI} `{reward:,}`", inline=True
        )

    embed.add_field(name="💰 錢包餘額", value=f"{NUNU_EMOJI} `{money:,}`", inline=True)

    embed.set_footer(text="極曜月葵 ✦ 星月同行")

    await interaction.response.send_message(embed=embed)

# 🧭 探險
@bot.tree.command(name="探險")
async def adventure(interaction: discord.Interaction):

    if interaction.channel.id != ADVENTURE_CHANNEL:

        embed = discord.Embed(
            title="🧭 星月探險",
            description=f"請前往 <#{ADVENTURE_CHANNEL}> 使用探險",
            color=discord.Color.blurple(),
        )

        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    user_id = str(interaction.user.id)

    c.execute(
        """
        SELECT money,last_adventure
        FROM users
        WHERE user_id=?
        """,
        (user_id,),
    )

    data = c.fetchone()

    if not data:

        await interaction.response.send_message("❌ 找不到帳戶資料", ephemeral=True)
        return

    money, last_adventure = data

    now = datetime.now()

    if last_adventure:

        last_time = datetime.fromisoformat(last_adventure)

        remain = 1800 - int((now - last_time).total_seconds())

        if remain > 0:

            minutes = remain // 60
            seconds = remain % 60

            await interaction.response.send_message(
                f"⏳ 探險冷卻中\n還需 {minutes}分 {seconds}秒", ephemeral=True
            )
            return

    roll = random.randint(1, 100)

    title = ""
    reward = 0

    # 🌌 神級
    if roll <= 5:

        title = random.choice(["🌌 星神降臨", "🌌 月神祝福", "🌌 時空裂縫"])

        reward = random.randint(5000, 20000)

    # 👑 Boss
    elif roll <= 15:

        title = random.choice(["👑 深淵魔狼", "👑 星辰巨龍", "👑 月影騎士"])

        reward = random.randint(1000, 8000)

    # ⚔️ 危險
    elif roll <= 35:

        title = random.choice(["⚔️ 流浪盜賊", "⚔️ 深林陷阱", "⚔️ 魔物襲擊"])

        reward = -random.randint(100, 1000)

    # 🌿 普通
    else:

        title = random.choice(["🌿 補給箱", "🌿 旅行商人", "🌿 遺失財寶"])

        reward = random.randint(100, 1000)

    money += reward

    if money < 0:
        money = 0

    c.execute(
        """
        UPDATE users
        SET money=?,
            last_adventure=?
        WHERE user_id=?
        """,
        (money, now.isoformat(), user_id),
    )

    conn.commit()

    embed = discord.Embed(title="🧭 星月探險", color=discord.Color.blurple())

    embed.add_field(name="📖 探險結果", value=f"```{title}```", inline=False)

    if reward >= 0:

        embed.add_field(
            name="🎉 獲得", value=f"{NUNU_EMOJI} `{reward:,}`", inline=False
        )

    else:

        embed.add_field(
            name="💸 損失", value=f"{NUNU_EMOJI} `{abs(reward):,}`", inline=False
        )

    embed.add_field(name="💰 錢包餘額", value=f"{NUNU_EMOJI} `{money:,}`", inline=False)

    embed.set_footer(text="極曜月葵 ✦ 星月探險")
    await interaction.response.send_message("🧭 正在離開月葵城...")

    msg = await interaction.original_response()

    await asyncio.sleep(1)

    await msg.edit(content="🌲 穿越迷霧森林...")

    await asyncio.sleep(1)

    await msg.edit(content="👀 搜尋遺跡蹤跡...")

    await asyncio.sleep(1)

    if roll <= 5:

        await msg.edit(content="🌌 神級氣息降臨...")

    elif roll <= 15:

        await msg.edit(content="👑 發現世界Boss...")

    elif roll <= 35:

        await msg.edit(content="⚔️ 遭遇危險事件...")

    else:

        await msg.edit(content="🎁 發現神秘寶箱...")

    await asyncio.sleep(1)

    await msg.edit(content=None, embed=embed)


# 🎒 背包功能已移除


# 🎁 贈送道具功能已移除


# ⚙️ 增加努努幣

@bot.tree.command(name="發努努幣")
@app_commands.rename(amount="金額", member="成員", role="身分組", everyone="發送全體")
@app_commands.describe(
    amount="發送金額", member="指定成員", role="指定身分組", everyone="是否發送給全體"
)
async def give_money(
    interaction: discord.Interaction,
    amount: int,
    member: discord.Member = None,
    role: discord.Role = None,
    everyone: bool = False,
):

    await interaction.response.defer()

    # 🔒 限制頻道
    if interaction.channel.id != 1510930723924611163:
        await interaction.followup.send("❌ 請到管理員頻道使用", ephemeral=True)
        return

    # 🔒 指定管理員使用者 ID
    ALLOWED_USERS = [
    1153640526063607820,  # 韓馨
    1218542666879598613,  # 星弦
    1301905168094335028,  # 曦兒
    806960151578804275,  # 小貓
    873202145367846942,  # 菜菜
    844778614268100638,  # 小E
]

    if interaction.user.id not in ALLOWED_USERS:
        await interaction.followup.send("❌ 你沒有權限", ephemeral=True)
        return
    
    # 🔒 至少選一個對象
    if not member and not role and not everyone:
        await interaction.followup.send("❌ 請選擇發送對象", ephemeral=True)
        return

    count = 0

    # 👤 單人
    if member:

        add_money(member.id, amount)

        count = 1

    # 👥 身分組
    elif role:

        for m in role.members:

            if m.bot:
                continue

            add_money(m.id, amount)

            count += 1

    # 🌍 全體
    elif everyone:

        for m in interaction.guild.members:

            if m.bot:
                continue

            add_money(m.id, amount)

            count += 1

    embed = discord.Embed(title="💰 發錢完成", color=discord.Color.green())

    embed.add_field(
        name="💵 發送金額", value=f"{NUNU_EMOJI} `{amount:,}`", inline=False
    )

    if member:
        embed.add_field(name="👤 發送對象", value=member.mention, inline=False)

    elif role:
        embed.add_field(name="🎭 發送對象", value=role.mention, inline=False)

    elif everyone:
        embed.add_field(name="🌍 發送對象", value="`全體成員`", inline=False)

    embed.add_field(name="👥 發送人數", value=f"`{count}` 人", inline=False)

    await interaction.followup.send(embed=embed)


# ==========================
# 🌙 建立抽獎
# ==========================


@bot.tree.command(name="抽獎建立", description="建立一場新的抽獎")
async def lottery_create(interaction: discord.Interaction):

    # -------------------------
    # 頻道限制
    # -------------------------

    if interaction.channel.id != LOTTERY_CHANNEL:

        await interaction.response.send_message(
            "❌ 請至抽獎頻道使用此指令。", ephemeral=True
        )
        return

    # -------------------------
    # 權限限制
    # -------------------------

    if interaction.user.id not in LOTTERY_MANAGERS:

        await interaction.response.send_message(
            "❌ 只有抽獎管理員可以建立抽獎。",
            ephemeral=True,
        )
        return

    # -------------------------
    # 選擇獎品
    # -------------------------

    embed = discord.Embed(
        title="🎁 建立抽獎",
        description=("請選擇本次抽獎的獎品類型。\n\n" "選擇後將會開啟對應的設定視窗。"),
        color=0xF1C40F,
    )

    await interaction.response.send_message(
        embed=embed, view=PrizeSelectView(), ephemeral=True
    )


# ==========================
# 🌐 Render 保活服務
# ==========================

class ReusableTCPServer(TCPServer):
    allow_reuse_address = True


def run_web():
    port = int(os.environ.get("PORT", 10000))

    with ReusableTCPServer(
        ("0.0.0.0", port),
        SimpleHTTPRequestHandler
    ) as httpd:

        print(f"🌐 Web Server 已啟動，Port：{port}")

        httpd.serve_forever()


threading.Thread(
    target=run_web,
    daemon=True
).start()


# ==========================
# 🌙 簽到條件抽獎系統
# ==========================

setup_streak_lottery(
    bot,
    LOTTERY_CHANNEL,
    LOTTERY_MANAGERS,
    LOTTERY_PING_ROLE,
)


# ==========================
# 🎲⚔️ 獨立遊戲系統載入
# ==========================

setup_bigsmall(
    bot,
    get_money=get_money,
    add_money=add_money,
    remove_money=remove_money,
    c=c,
    conn=conn,
    discord=discord,
    app_commands=app_commands,
    random=random,
    asyncio=asyncio,
    datetime=datetime,
    timedelta=timedelta,
    MIN_BET=MIN_BET,
    MAX_BET=MAX_BET,
    CASINO_FEE_RATE=CASINO_FEE_RATE,
    NUNU_EMOJI=NUNU_EMOJI,
    BIGSMALL_CHANNEL=BIGSMALL_CHANNEL,
)

setup_duel(
    bot,
    get_money=get_money,
    add_money=add_money,
    remove_money=remove_money,
    c=c,
    conn=conn,
    discord=discord,
    app_commands=app_commands,
    random=random,
    asyncio=asyncio,
    datetime=datetime,
    timedelta=timedelta,
    MIN_BET=MIN_BET,
    MAX_BET=MAX_BET,
    CASINO_FEE_RATE=CASINO_FEE_RATE,
    NUNU_EMOJI=NUNU_EMOJI,
    DUEL_CHANNEL=DUEL_CHANNEL,
)

setup_slot(
    bot,
    c=c,
    conn=conn,
    discord=discord,
    app_commands=app_commands,
    asyncio=asyncio,
    MIN_BET=MIN_BET,
    MAX_BET=MAX_BET,
    CASINO_FEE_RATE=CASINO_FEE_RATE,
    NUNU_EMOJI=NUNU_EMOJI,
    SLOT_CHANNEL=SLOT_CHANNEL,
)

bot.run(os.getenv("TOKEN"))
