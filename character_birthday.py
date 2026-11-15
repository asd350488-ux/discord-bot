# ==========================
# 🎂 Moon Bot v2｜角色生日系統
# ==========================

import discord
from discord.ext import tasks
from discord.ui import View, Select, Modal, TextInput

import sqlite3
from datetime import datetime, timedelta
import calendar
import pytz

from database import DB_PATH


# ==========================
# 🎂 基本設定
# ==========================

CHARACTER_BIRTHDAY_CHANNEL = 1510930723924611163

TIMEZONE = pytz.timezone("Asia/Taipei")


# ==========================
# 👑 可使用的媽咪
# ==========================

MOMMY_LIST = {
    "小貓媽咪": 806960151578804275,
    "韓馨媽咪": 1153640526063607820,
    "星弦媽咪": 1218542666879598613,
    "曦兒媽咪": 1301905168094335028,
}


# ==========================
# 🗄️ 初始化資料庫
# ==========================


def init_character_birthday_db():

    conn = sqlite3.connect(DB_PATH)

    c = conn.cursor()

    # ==========================
    # 🎂 角色生日資料
    # ==========================

    c.execute("""
        CREATE TABLE IF NOT EXISTS character_birthdays (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mommy_name TEXT NOT NULL,
            character_name TEXT NOT NULL,
            month INTEGER NOT NULL,
            day INTEGER NOT NULL,
            UNIQUE(mommy_name, character_name)
        )
    """)

    # ==========================
    # 🔔 提醒紀錄
    # ==========================

    c.execute("""
        CREATE TABLE IF NOT EXISTS character_birthday_reminders (
            reminder_date TEXT PRIMARY KEY
        )
    """)

    conn.commit()
    conn.close()


# 啟動時初始化資料表
init_character_birthday_db()


# ==========================
# 👑 媽咪選擇
# ==========================


class MommySelect(Select):

    def __init__(self):

        options = [
            discord.SelectOption(
                label=mommy_name,
                value=str(user_id),
                emoji="👑"
            )
            for mommy_name, user_id in MOMMY_LIST.items()
        ]

        super().__init__(
            placeholder="👑 請選擇要設定哪位媽咪",
            options=options
        )

    async def callback(
        self,
        interaction: discord.Interaction
    ):

        # ==========================
        # 🔐 頻道限制
        # ==========================

        if interaction.channel_id != CHARACTER_BIRTHDAY_CHANNEL:

            await interaction.response.send_message(
                "❌ 請至角色生日專用頻道使用此功能。",
                ephemeral=True
            )
            return

        # ==========================
        # 🔐 媽咪本人驗證
        # ==========================

        selected_user_id = int(self.values[0])

        if interaction.user.id != selected_user_id:

            await interaction.response.send_message(
                "❌ 你不能替其他媽咪設定角色生日。",
                ephemeral=True
            )
            return

        # ==========================
        # 👑 找到媽咪名稱
        # ==========================

        mommy_name = next(
            name
            for name, user_id in MOMMY_LIST.items()
            if user_id == selected_user_id
        )

        # ==========================
        # 🎂 開啟設定表單
        # ==========================

        await interaction.response.send_modal(
            CharacterBirthdayModal(mommy_name)
        )


# ==========================
# 🎂 角色生日 Modal
# ==========================


class CharacterBirthdayModal(Modal):

    def __init__(self, mommy_name):

        super().__init__(
            title="🎂 設定角色生日"
        )

        self.mommy_name = mommy_name

        # ==========================
        # 🎭 角色名稱
        # ==========================

        self.character_name = TextInput(
            label="🎭 角色名稱",
            placeholder="例如：黎沐昊",
            required=True,
            max_length=50
        )

        # ==========================
        # 🎂 角色生日
        # ==========================

        self.birthday = TextInput(
            label="🎂 角色生日",
            placeholder="例如：8/25",
            required=True,
            max_length=5
        )

        self.add_item(self.character_name)
        self.add_item(self.birthday)

    async def on_submit(
        self,
        interaction: discord.Interaction
    ):

        # ==========================
        # 📝 取得資料
        # ==========================

        character_name = self.character_name.value.strip()
        birthday_text = self.birthday.value.strip()

        # ==========================
        # ❌ 角色名稱檢查
        # ==========================

        if not character_name:

            await interaction.response.send_message(
                "❌ 角色名稱不能為空白。",
                ephemeral=True
            )
            return

        # ==========================
        # 🎂 生日格式檢查
        # ==========================

        try:

            parts = birthday_text.split("/")

            if len(parts) != 2:
                raise ValueError

            month = int(parts[0])
            day = int(parts[1])

        except (ValueError, TypeError):

            await interaction.response.send_message(
                "❌ 生日格式錯誤。\n\n"
                "請使用 **月/日** 格式，例如：`8/25`。",
                ephemeral=True
            )
            return

        # ==========================
        # 📅 月份檢查
        # ==========================

        if month < 1 or month > 12:

            await interaction.response.send_message(
                "❌ 月份必須介於 **1～12 月**。",
                ephemeral=True
            )
            return

        # ==========================
        # 📅 日期檢查
        # ==========================

        max_day = calendar.monthrange(
            2000,
            month
        )[1]

        if day < 1 or day > max_day:

            await interaction.response.send_message(
                f"❌ **{month}月** 沒有 **{day}日**。",
                ephemeral=True
            )
            return

        # ==========================
        # 💾 儲存資料
        # ==========================

        conn = sqlite3.connect(DB_PATH)

        c = conn.cursor()

        c.execute(
            """
            INSERT INTO character_birthdays
            (
                mommy_name,
                character_name,
                month,
                day
            )
            VALUES (?, ?, ?, ?)

            ON CONFLICT(mommy_name, character_name)
            DO UPDATE SET
                month = excluded.month,
                day = excluded.day
            """,
            (
                self.mommy_name,
                character_name,
                month,
                day
            )
        )

        conn.commit()
        conn.close()

        # ==========================
        # 🎉 完成
        # ==========================

        await interaction.response.send_message(
            "🎉 **角色生日設定完成！**\n\n"
            f"👑 媽咪：**{self.mommy_name}**\n"
            f"🎭 角色：**{character_name}**\n"
            f"🎂 生日：**{month}月{day}日**\n\n"
            "💾 生日資料已成功保存。",
            ephemeral=True
        )


# ==========================
# 🎂 設定生日 View
# ==========================


class CharacterBirthdaySettingView(View):

    def __init__(self):

        super().__init__(
            timeout=180
        )

        self.add_item(
            MommySelect()
        )

    # ==========================
    # ✏️ 修改角色生日
    # ==========================

    @discord.ui.button(
        label="修改角色生日",
        emoji="✏️",
        style=discord.ButtonStyle.primary
    )
    async def edit_birthday_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        if interaction.channel_id != CHARACTER_BIRTHDAY_CHANNEL:

            await interaction.response.send_message(
                "❌ 請至角色生日專用頻道使用此功能。",
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            "✏️ **修改角色生日**\n\n"
            "請先選擇自己的媽咪名稱。",
            view=CharacterBirthdayEditMommyView(),
            ephemeral=True
        )


# ==========================
# ✏️ 修改生日｜選擇媽咪
# ==========================


class CharacterBirthdayEditMommySelect(Select):

    def __init__(self):

        options = [
            discord.SelectOption(
                label=mommy_name,
                value=str(user_id),
                emoji="👑"
            )
            for mommy_name, user_id in MOMMY_LIST.items()
        ]

        super().__init__(
            placeholder="👑 請選擇要修改資料的媽咪",
            options=options
        )

    async def callback(
        self,
        interaction: discord.Interaction
    ):

        if interaction.channel_id != CHARACTER_BIRTHDAY_CHANNEL:

            await interaction.response.send_message(
                "❌ 請至角色生日專用頻道使用此功能。",
                ephemeral=True
            )
            return

        selected_user_id = int(self.values[0])

        if interaction.user.id != selected_user_id:

            await interaction.response.send_message(
                "❌ 你不能修改其他媽咪的角色生日。",
                ephemeral=True
            )
            return

        mommy_name = next(
            name
            for name, user_id in MOMMY_LIST.items()
            if user_id == selected_user_id
        )

        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()

        c.execute(
            """
            SELECT character_name, month, day
            FROM character_birthdays
            WHERE mommy_name = ?
            ORDER BY character_name ASC
            """,
            (mommy_name,)
        )

        rows = c.fetchall()
        conn.close()

        if not rows:

            await interaction.response.send_message(
                "🎂 目前沒有登記角色生日，請先使用新增設定功能。",
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"✏️ **{mommy_name}｜選擇要修改的角色**\n\n"
            "請選擇角色，接著即可修改角色名稱及生日。",
            view=CharacterBirthdayEditCharacterView(
                mommy_name,
                interaction.user.id,
                rows
            ),
            ephemeral=True
        )


# ==========================
# ✏️ 修改生日｜媽咪選擇 View
# ==========================


class CharacterBirthdayEditMommyView(View):

    def __init__(self):

        super().__init__(timeout=180)
        self.add_item(CharacterBirthdayEditMommySelect())


# ==========================
# ✏️ 修改生日｜選擇角色
# ==========================


class CharacterBirthdayEditCharacterSelect(Select):

    def __init__(self, mommy_name, rows):

        self.mommy_name = mommy_name
        self.rows = rows

        options = [
            discord.SelectOption(
                label=row[0][:100],
                value=str(index),
                description=f"原生日：{row[1]}月{row[2]}日"
            )
            for index, row in enumerate(rows[:25])
        ]

        super().__init__(
            placeholder="🎭 請選擇要修改的角色",
            options=options
        )

    async def callback(
        self,
        interaction: discord.Interaction
    ):

        if interaction.channel_id != CHARACTER_BIRTHDAY_CHANNEL:

            await interaction.response.send_message(
                "❌ 請至角色生日專用頻道使用此功能。",
                ephemeral=True
            )
            return

        expected_user_id = MOMMY_LIST.get(self.mommy_name)

        if interaction.user.id != expected_user_id:

            await interaction.response.send_message(
                "❌ 你不能修改其他媽咪的角色生日。",
                ephemeral=True
            )
            return

        index = int(self.values[0])
        character_name, month, day = self.rows[index]

        await interaction.response.send_modal(
            CharacterBirthdayEditModal(
                self.mommy_name,
                character_name,
                month,
                day
            )
        )


# ==========================
# ✏️ 修改生日｜角色選擇 View
# ==========================


class CharacterBirthdayEditCharacterView(View):

    def __init__(self, mommy_name, user_id, rows):

        super().__init__(timeout=180)
        self.mommy_name = mommy_name
        self.user_id = user_id
        self.add_item(
            CharacterBirthdayEditCharacterSelect(
                mommy_name,
                rows
            )
        )

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ):

        if interaction.user.id != self.user_id:

            await interaction.response.send_message(
                "❌ 這不是你的角色生日修改頁面。",
                ephemeral=True
            )
            return False

        return True


# ==========================
# ✏️ 修改生日｜編輯表單
# ==========================


class CharacterBirthdayEditModal(Modal):

    def __init__(self, mommy_name, old_character_name, month, day):

        super().__init__(title="✏️ 修改角色生日")

        self.mommy_name = mommy_name
        self.old_character_name = old_character_name

        self.character_name = TextInput(
            label="🎭 角色名稱",
            default=old_character_name,
            required=True,
            max_length=50
        )

        self.birthday = TextInput(
            label="🎂 角色生日（月/日）",
            default=f"{month}/{day}",
            required=True,
            max_length=5
        )

        self.add_item(self.character_name)
        self.add_item(self.birthday)

    async def on_submit(
        self,
        interaction: discord.Interaction
    ):

        if interaction.channel_id != CHARACTER_BIRTHDAY_CHANNEL:

            await interaction.response.send_message(
                "❌ 請至角色生日專用頻道使用此功能。",
                ephemeral=True
            )
            return

        if interaction.user.id != MOMMY_LIST.get(self.mommy_name):

            await interaction.response.send_message(
                "❌ 你不能修改其他媽咪的角色生日。",
                ephemeral=True
            )
            return

        new_character_name = self.character_name.value.strip()
        birthday_text = self.birthday.value.strip()

        if not new_character_name:

            await interaction.response.send_message(
                "❌ 角色名稱不能為空白。",
                ephemeral=True
            )
            return

        try:

            parts = birthday_text.split("/")

            if len(parts) != 2:
                raise ValueError

            month = int(parts[0])
            day = int(parts[1])

        except (ValueError, TypeError):

            await interaction.response.send_message(
                "❌ 生日格式錯誤，請使用月/日格式，例如：8/25。",
                ephemeral=True
            )
            return

        if month < 1 or month > 12:

            await interaction.response.send_message(
                "❌ 月份必須介於 1～12 月。",
                ephemeral=True
            )
            return

        max_day = calendar.monthrange(2000, month)[1]

        if day < 1 or day > max_day:

            await interaction.response.send_message(
                f"❌ {month}月沒有{day}日。",
                ephemeral=True
            )
            return

        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()

        try:

            c.execute(
                """
                UPDATE character_birthdays
                SET character_name = ?, month = ?, day = ?
                WHERE mommy_name = ? AND character_name = ?
                """,
                (
                    new_character_name,
                    month,
                    day,
                    self.mommy_name,
                    self.old_character_name
                )
            )

            if c.rowcount == 0:

                conn.rollback()
                await interaction.response.send_message(
                    "❌ 找不到原本的角色生日資料，請重新操作。",
                    ephemeral=True
                )
                return

            conn.commit()

        except sqlite3.IntegrityError:

            conn.rollback()
            await interaction.response.send_message(
                "❌ 這個角色名稱已經登記過了，請確認名稱是否重複。",
                ephemeral=True
            )
            return

        finally:
            conn.close()

        await interaction.response.send_message(
            "🎉 **角色生日修改完成！**\n\n"
            f"👑 媽咪：**{self.mommy_name}**\n"
            f"🎭 角色：**{self.old_character_name}** → **{new_character_name}**\n"
            f"🎂 新生日：**{month}月{day}日**\n\n"
            "💾 生日資料已成功更新。",
            ephemeral=True
        )


# ==========================
# 🎂 設定角色生日指令
# ==========================


async def setup_character_birthday_commands(bot):

    @bot.tree.command(
        name="設定角色生日",
        description="設定角色的生日"
    )
    async def set_character_birthday(
        interaction: discord.Interaction
    ):

        # ==========================
        # 🔐 頻道限制
        # ==========================

        if interaction.channel_id != CHARACTER_BIRTHDAY_CHANNEL:

            await interaction.response.send_message(
                "❌ 請至角色生日專用頻道使用此功能。",
                ephemeral=True
            )
            return

        # ==========================
        # 🎂 開始設定
        # ==========================

        await interaction.response.send_message(
            "🎂 **角色生日設定**\n\n"
            "請先選擇要設定哪位媽咪的角色生日。",
            view=CharacterBirthdaySettingView(),
            ephemeral=True
        )


# ==========================
# 🔍 查詢角色生日
# ==========================
# ==========================
# 📖 角色生日分頁 View
# ==========================


class CharacterBirthdayPageView(View):

    def __init__(
        self,
        interaction_user_id,
        pages,
        current_page=0
    ):

        super().__init__(
            timeout=180
        )

        self.interaction_user_id = interaction_user_id
        self.pages = pages
        self.current_page = current_page

        # ==========================
        # ⬅️ 上一頁
        # ==========================

        self.previous_button.disabled = (
            self.current_page <= 0
        )

        # ==========================
        # ➡️ 下一頁
        # ==========================

        self.next_button.disabled = (
            self.current_page >= len(self.pages) - 1
        )

    # ==========================
    # 🔐 操作權限
    # ==========================

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ):

        if interaction.user.id != self.interaction_user_id:

            await interaction.response.send_message(
                "❌ 這不是你的生日查詢頁面。",
                ephemeral=True
            )

            return False

        return True

    # ==========================
    # ⬅️ 上一頁
    # ==========================

    @discord.ui.button(
        label="上一頁",
        emoji="⬅️",
        style=discord.ButtonStyle.secondary
    )
    async def previous_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        self.current_page -= 1

        await interaction.response.edit_message(
            embed=create_character_birthday_embed(
                self.pages,
                self.current_page
            ),
            view=CharacterBirthdayPageView(
                self.interaction_user_id,
                self.pages,
                self.current_page
            )
        )

    # ==========================
    # ➡️ 下一頁
    # ==========================

    @discord.ui.button(
        label="下一頁",
        emoji="➡️",
        style=discord.ButtonStyle.secondary
    )
    async def next_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        self.current_page += 1

        await interaction.response.edit_message(
            embed=create_character_birthday_embed(
                self.pages,
                self.current_page
            ),
            view=CharacterBirthdayPageView(
                self.interaction_user_id,
                self.pages,
                self.current_page
            )
        )


# ==========================
# 🎂 建立生日 Embed
# ==========================


def create_character_birthday_embed(
    pages,
    current_page
):

    page = pages[current_page]

    birthday_text = ""

    for mommy_name, character_name, month, day in page:

        birthday_text += (
            f"👑 **{mommy_name}**\n"
            f"└ 🎭 {character_name}　"
            f"🎂 {month}月{day}日\n\n"
        )

    embed = discord.Embed(
        title="🎂 角色生日一覽",
        description=birthday_text,
        color=discord.Color.blurple()
    )

    embed.set_footer(
        text=(
            f"🌙 角色生日紀錄　"
            f"第 {current_page + 1} / {len(pages)} 頁"
        )
    )

    return embed


# ==========================
# 🔍 查詢角色生日
# ==========================


async def show_character_birthdays(
    interaction: discord.Interaction
):

    # ==========================
    # 🗄️ 讀取資料
    # ==========================

    conn = sqlite3.connect(DB_PATH)

    c = conn.cursor()

    c.execute(
        """
        SELECT mommy_name, character_name, month, day
        FROM character_birthdays
        ORDER BY
            month ASC,
            day ASC,
            mommy_name ASC,
            character_name ASC
        """
    )

    rows = c.fetchall()

    conn.close()

    # ==========================
    # ❌ 尚無資料
    # ==========================

    if not rows:

        await interaction.response.send_message(
            "🎂 目前還沒有登記任何角色生日。",
            ephemeral=True
        )

        return

    # ==========================
    # 📖 每頁 15 隻角色
    # ==========================

    page_size = 15

    pages = [
        rows[
            i:i + page_size
        ]
        for i in range(
            0,
            len(rows),
            page_size
        )
    ]

    # ==========================
    # 📋 顯示第一頁
    # ==========================

    await interaction.response.send_message(
        embed=create_character_birthday_embed(
            pages,
            0
        ),
        view=CharacterBirthdayPageView(
            interaction.user.id,
            pages,
            0
        )
    )


# ==========================
# 🎂 角色生日查詢指令
# ==========================


async def setup_character_birthday_query(bot):

    @bot.tree.command(
        name="角色生日",
        description="查看所有角色生日"
    )
    async def character_birthday(
        interaction: discord.Interaction
    ):

        # ==========================
        # 🔐 頻道限制
        # ==========================

        if interaction.channel_id != CHARACTER_BIRTHDAY_CHANNEL:

            await interaction.response.send_message(
                "❌ 請至角色生日專用頻道使用此功能。",
                ephemeral=True
            )
            return

        await show_character_birthdays(
            interaction
        )


# ==========================
# 🔔 檢查明日生日
# ==========================


async def check_character_birthdays(bot):

    now = datetime.now(TIMEZONE)

    # ==========================
    # 📅 計算明天
    # ==========================

    tomorrow = now + timedelta(days=1)

    tomorrow_month = tomorrow.month
    tomorrow_day = tomorrow.day

    reminder_date = tomorrow.strftime("%Y-%m-%d")

    # ==========================
    # 🗄️ 開啟資料庫
    # ==========================

    conn = sqlite3.connect(DB_PATH)

    c = conn.cursor()

    # ==========================
    # 🔔 是否已經提醒
    # ==========================

    c.execute(
        """
        SELECT 1
        FROM character_birthday_reminders
        WHERE reminder_date = ?
        """,
        (reminder_date,)
    )

    if c.fetchone():

        conn.close()
        return

    # ==========================
    # 🎂 查詢明日生日
    # ==========================

    c.execute(
        """
        SELECT mommy_name, character_name
        FROM character_birthdays
        WHERE month = ?
        AND day = ?
        ORDER BY mommy_name ASC, character_name ASC
        """,
        (
            tomorrow_month,
            tomorrow_day
        )
    )

    rows = c.fetchall()

    # ==========================
    # ❌ 沒有生日
    # ==========================

    if not rows:

        conn.close()
        return

    # ==========================
    # 📢 找到提醒頻道
    # ==========================

    channel = bot.get_channel(
        CHARACTER_BIRTHDAY_CHANNEL
    )

    if channel is None:

        conn.close()
        return

    # ==========================
    # 🎂 整理提醒內容
    # ==========================

    birthday_text = ""

    for mommy_name, character_name in rows:

        birthday_text += (
            f"👑 **{mommy_name}**\n"
            f"└ 🎭 **{character_name}**\n\n"
        )

    # ==========================
    # 🔔 發送提醒
    # ==========================

    embed = discord.Embed(
        title="🎂 明日角色生日提醒",
        description=(
            f"明天是 **{tomorrow_month}月{tomorrow_day}日**！\n\n"
            f"{birthday_text}"
            "💕 媽咪們可以考慮安排生日活動喔！"
        ),
        color=discord.Color.gold()
    )

    embed.set_footer(
        text="🌙 角色生日提醒"
    )

    await channel.send(
        embed=embed
    )

    # ==========================
    # 💾 記錄提醒
    # ==========================

    c.execute(
        """
        INSERT OR IGNORE INTO character_birthday_reminders
        (reminder_date)
        VALUES (?)
        """,
        (reminder_date,)
    )

    conn.commit()
    conn.close()


# ==========================
# ⏰ 每日生日檢查
# ==========================


@tasks.loop(
    minutes=1
)
async def character_birthday_check_loop(bot):

    now = datetime.now(TIMEZONE)

    # ==========================
    # 🕗 每天 07:00 檢查
    # ==========================

    if now.hour != 7 or now.minute != 0:

        return

    await check_character_birthdays(bot)


# ==========================
# 🔄 啟動生日提醒
# ==========================


def start_character_birthday_loop(bot):

    if not character_birthday_check_loop.is_running():

        character_birthday_check_loop.start(bot)


# ==========================
# 🌙 角色生日系統啟動
# ==========================


_character_birthday_setup_done = False


async def setup_character_birthday(bot):

    global _character_birthday_setup_done

    # ==========================
    # 🔒 防止重複註冊
    # ==========================

    if _character_birthday_setup_done:

        return

    _character_birthday_setup_done = True

    # ==========================
    # 🎂 註冊設定指令
    # ==========================

    await setup_character_birthday_commands(bot)

    # ==========================
    # 🔍 註冊查詢指令
    # ==========================

    await setup_character_birthday_query(bot)

    # ==========================
    # 🔔 啟動提醒
    # ==========================

    start_character_birthday_loop(bot)