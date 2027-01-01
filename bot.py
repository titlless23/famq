import os
import sqlite3
import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = int(os.getenv("GUILD_ID", "0"))
APPLICATION_CHANNEL_ID = int(os.getenv("APPLICATION_CHANNEL_ID", "0"))
LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "0"))
RECRUIT_ROLE_ID = int(os.getenv("RECRUIT_ROLE_ID", "0"))
DEP_OWN_ROLE_ID = int(os.getenv("DEP_OWN_ROLE_ID", "0"))
OWN_ROLE_ID = int(os.getenv("OWN_ROLE_ID", "0"))
TEST_ROLE_ID = int(os.getenv("TEST_ROLE_ID", "0"))
VOICE_1_ID = int(os.getenv("VOICE_1_ID", "0"))
VOICE_2_ID = int(os.getenv("VOICE_2_ID", "0"))
DB_PATH = os.getenv("DB_PATH", "applications.sqlite3")

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
db.execute("""
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    applicant_id INTEGER NOT NULL,
    applicant_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    answers TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    reviewed_by INTEGER,
    review_note TEXT,
    application_message_id INTEGER,
    application_channel_id INTEGER
)
""")
db.commit()


def staff_member(member: discord.Member) -> bool:
    allowed = {x for x in (RECRUIT_ROLE_ID, DEP_OWN_ROLE_ID, OWN_ROLE_ID) if x}
    return any(role.id in allowed for role in member.roles)


def owner_member(member: discord.Member) -> bool:
    allowed = {x for x in (DEP_OWN_ROLE_ID, OWN_ROLE_ID) if x}
    return any(role.id in allowed for role in member.roles)


def role_mentions(guild: discord.Guild) -> str:
    ids = [RECRUIT_ROLE_ID, DEP_OWN_ROLE_ID, OWN_ROLE_ID]
    return " ".join(f"<@&{rid}>" for rid in ids if rid and guild.get_role(rid))


def get_channels(guild: discord.Guild):
    return guild.get_channel(APPLICATION_CHANNEL_ID), guild.get_channel(LOG_CHANNEL_ID)


def question_labels(kind: str):
    if kind == "RP":
        return [
            "Ваше имя",
            "Ваш статический ID",
            "Ваш возраст",
            "Почему вы выбрали именно нас",
            "Ваш Discord для связи",
        ]
    return [
        "Ваше имя",
        "Ваш статический ID",
        "Ваш возраст",
        "Откат стрельбы/капта/МCЛ",
        "Были ли вы в других семьях и почему ушли",
    ]


def format_answers(kind: str, values: list[str]) -> str:
    return "\n\n".join(
        f"**{label}:**\n{value}"
        for label, value in zip(question_labels(kind), values)
    )


def db_row(app_id: int):
    return db.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()


async def send_log(guild: discord.Guild, *, title: str, description: str,
                   color: discord.Color = discord.Color.blurple()):
    channel = guild.get_channel(LOG_CHANNEL_ID)
    if not channel:
        logging.warning("LOG_CHANNEL_ID не найден или не настроен")
        return
    embed = discord.Embed(title=title, description=description[:4000], color=color,
                          timestamp=datetime.now(timezone.utc))
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        logging.exception("Не удалось отправить запись в канал логов")


async def log_new_application(guild: discord.Guild, app_id: int, applicant: discord.abc.User,
                              kind: str, answers: str, created: datetime):
    channel = guild.get_channel(LOG_CHANNEL_ID)
    if not channel:
        logging.warning("LOG_CHANNEL_ID не найден или не настроен")
        return
    embed = discord.Embed(
        title=f"Полная анкета №{app_id} • {kind}",
        description=answers[:4000],
        color=discord.Color.dark_teal(),
        timestamp=created,
    )
    embed.add_field(name="Заявитель", value=f"{applicant} (<@{applicant.id}>)", inline=False)
    embed.add_field(name="Discord ID", value=str(applicant.id), inline=True)
    embed.add_field(name="Статус", value="На рассмотрении", inline=True)
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        logging.exception("Не удалось отправить полную анкету в лог-канал")


class ApplicationModal(discord.ui.Modal):
    def __init__(self, kind: str):
        self.kind = kind
        if kind == "RP":
            fields = [
                ("Ваше имя", "Введите имя", 100, discord.TextStyle.short),
                ("Ваш статический ID", "Введите статический ID", 30, discord.TextStyle.short),
                ("Ваш возраст", "Введите возраст", 10, discord.TextStyle.short),
                ("Почему вы выбрали именно нас", "Расскажите о мотивации", 1000, discord.TextStyle.paragraph),
                ("Ваш Discord для связи", "Например: name или @name", 100, discord.TextStyle.short),
            ]
            title = "Анкета • РП"
        else:
            # CAPT deliberately has exactly five fields: no Discord contact question.
            fields = [
                ("Ваше имя", "Введите имя", 100, discord.TextStyle.short),
                ("Ваш статический ID", "Введите статический ID", 30, discord.TextStyle.short),
                ("Ваш возраст", "Введите возраст", 10, discord.TextStyle.short),
                ("Откат стрельбы/капта/МCЛ", "Опишите ваши откаты", 1000, discord.TextStyle.paragraph),
                ("Были ли вы в других семьях и почему ушли", "Укажите семьи и причины ухода", 1000, discord.TextStyle.paragraph),
            ]
            title = "Анкета • CAPT"

        super().__init__(title=title, timeout=600)
        self.fields_list = []
        for label, placeholder, max_len, style in fields:
            item = discord.ui.TextInput(
                label=label, placeholder=placeholder, max_length=max_len,
                style=style, required=True
            )
            self.fields_list.append(item)
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                "Анкету можно отправить только на сервере.", ephemeral=True
            )

        values = [str(field.value).strip() for field in self.fields_list]
        body = format_answers(self.kind, values)
        created = datetime.now(timezone.utc)
        cur = db.execute(
            """INSERT INTO applications
               (applicant_id, applicant_name, kind, answers, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (interaction.user.id, str(interaction.user), self.kind, body, created.isoformat())
        )
        app_id = cur.lastrowid
        db.commit()

        app_channel, _ = get_channels(interaction.guild)
        if not app_channel:
            await interaction.response.send_message(
                "Канал заявок не настроен. Сообщите администрации.", ephemeral=True
            )
            return

        embed = discord.Embed(
            title=f"Заявка №{app_id} • {self.kind}",
            description=body[:4000],
            color=discord.Color.dark_teal(),
            timestamp=created
        )
        embed.add_field(
            name="Автор",
            value=f"{interaction.user.mention} (`{interaction.user.id}`)",
            inline=False
        )
        embed.add_field(name="Статус", value="На рассмотрении", inline=False)

        msg = await app_channel.send(
            content=role_mentions(interaction.guild),
            embed=embed,
            view=ReviewView(app_id),
            allowed_mentions=discord.AllowedMentions(roles=True, users=False, everyone=False)
        )
        db.execute(
            "UPDATE applications SET application_message_id=?, application_channel_id=? WHERE id=?",
            (msg.id, app_channel.id, app_id)
        )
        db.commit()

        # The log channel receives a separate full copy of the submitted questionnaire.
        await log_new_application(interaction.guild, app_id, interaction.user,
                                  self.kind, body, created)

        await interaction.response.send_message(
            f"Ваша заявка №{app_id} отправлена. Решение появится в личных сообщениях.",
            ephemeral=True
        )


class RejectModal(discord.ui.Modal, title="Отклонение заявки"):
    reason = discord.ui.TextInput(
        label="Причина отклонения", placeholder="Укажите причину",
        style=discord.TextStyle.paragraph, max_length=1000, required=True
    )

    def __init__(self, app_id: int):
        super().__init__()
        self.app_id = app_id

    async def on_submit(self, interaction: discord.Interaction):
        row = db_row(self.app_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("Заявка уже обработана.", ephemeral=True)

        reason = str(self.reason.value).strip()
        db.execute(
            "UPDATE applications SET status='rejected', reviewed_by=?, review_note=? WHERE id=?",
            (interaction.user.id, reason, self.app_id)
        )
        db.commit()
        await update_application_embed(interaction.guild, self.app_id, "Отклонена", interaction.user, reason)

        applicant = interaction.guild.get_member(row["applicant_id"])
        if applicant:
            try:
                await applicant.send(f"Ваша заявка №{self.app_id} была отклонена. Причина: {reason}")
            except discord.Forbidden:
                pass

        await send_log(
            interaction.guild,
            title=f"Заявка №{self.app_id} • Отклонена",
            description=f"Заявитель ID: `{row['applicant_id']}`\n"
                        f"Отклонил: <@{interaction.user.id}>\nПричина: {reason}",
            color=discord.Color.red()
        )
        await interaction.response.send_message("Заявка отклонена.", ephemeral=True)


async def update_application_embed(guild, app_id, status, actor, note=None):
    row = db_row(app_id)
    if not row:
        return
    channel = guild.get_channel(row["application_channel_id"]) if row["application_channel_id"] else None
    if not channel:
        return
    try:
        msg = await channel.fetch_message(row["application_message_id"])
    except (discord.NotFound, discord.Forbidden, TypeError, discord.HTTPException):
        return

    embed = msg.embeds[0] if msg.embeds else discord.Embed(title=f"Заявка №{app_id}")
    embed.color = discord.Color.green() if status == "Принята" else (
        discord.Color.red() if status == "Отклонена" else discord.Color.orange()
    )
    status_value = f"{status} • {actor.mention}"
    status_field_index = next(
        (i for i, f in enumerate(embed.fields) if f.name == "Статус"), None
    )
    if status_field_index is not None:
        embed.set_field_at(status_field_index, name="Статус", value=status_value, inline=False)
    else:
        embed.add_field(name="Статус", value=status_value, inline=False)
    if note:
        embed.add_field(name="Комментарий", value=note[:1024], inline=False)
    await msg.edit(embed=embed, view=ReviewView(app_id) if status == "Вызван на обзвон" else None)


class VoiceChoice(discord.ui.Select):
    def __init__(self, app_id: int):
        self.app_id = app_id
        super().__init__(
            placeholder="Выберите голосовой канал",
            options=[
                discord.SelectOption(label="Обзвон 1", value="1"),
                discord.SelectOption(label="Обзвон 2", value="2"),
            ]
        )

    async def callback(self, interaction: discord.Interaction):
        row = db_row(self.app_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("Заявка уже обработана.", ephemeral=True)

        channel_id = VOICE_1_ID if self.values[0] == "1" else VOICE_2_ID
        channel = interaction.guild.get_channel(channel_id) if channel_id else None
        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            return await interaction.response.send_message(
                "Выбранный голосовой канал не настроен. Проверьте ID в .env.", ephemeral=True
            )

        applicant = interaction.guild.get_member(row["applicant_id"])
        dm_sent = False
        if applicant:
            try:
                await applicant.send(
                    f"Вас вызвали на обзвон по заявке №{self.app_id}.\n"
                    f"Голосовой канал: {channel.mention}\n"
                    f"Ссылка: https://discord.com/channels/{interaction.guild.id}/{channel.id}"
                )
                dm_sent = True
            except discord.Forbidden:
                pass

        db.execute(
            "UPDATE applications SET reviewed_by=?, review_note=? WHERE id=?",
            (interaction.user.id, f"Вызов: {channel.name}", self.app_id)
        )
        db.commit()
        await update_application_embed(
            interaction.guild, self.app_id, "Вызван на обзвон", interaction.user, channel.mention
        )
        await send_log(
            interaction.guild,
            title=f"Заявка №{self.app_id} • Вызов на обзвон",
            description=f"Заявитель ID: `{row['applicant_id']}`\n"
                        f"Вызвал: <@{interaction.user.id}>\nКанал: {channel.mention}\n"
                        f"ЛС отправлено: {'да' if dm_sent else 'нет (возможно, закрыты ЛС)'}",
            color=discord.Color.orange()
        )
        await interaction.response.send_message(
            f"Уведомление обработано. Канал: {channel.mention}", ephemeral=True
        )


class VoiceChoiceView(discord.ui.View):
    def __init__(self, app_id):
        super().__init__(timeout=180)
        self.add_item(VoiceChoice(app_id))


class ReviewView(discord.ui.View):
    def __init__(self, app_id: int):
        super().__init__(timeout=None)
        self.app_id = app_id

        accept = discord.ui.Button(
            label="Принять", style=discord.ButtonStyle.success,
            custom_id=f"app:{app_id}:accept"
        )
        reject = discord.ui.Button(
            label="Отклонить", style=discord.ButtonStyle.danger,
            custom_id=f"app:{app_id}:reject"
        )
        call = discord.ui.Button(
            label="Вызвать на обзвон", style=discord.ButtonStyle.primary,
            custom_id=f"app:{app_id}:call"
        )
        accept.callback = self.accept
        reject.callback = self.reject
        call.callback = self.call
        self.add_item(accept)
        self.add_item(reject)
        self.add_item(call)

    async def check(self, interaction):
        if not isinstance(interaction.user, discord.Member) or not staff_member(interaction.user):
            await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
            return False
        return True

    async def accept(self, interaction):
        if not await self.check(interaction):
            return
        row = db_row(self.app_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("Заявка уже обработана.", ephemeral=True)

        member = interaction.guild.get_member(row["applicant_id"])
        test_role = interaction.guild.get_role(TEST_ROLE_ID)
        if not member:
            try:
                member = await interaction.guild.fetch_member(row["applicant_id"])
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                member = None

        if member and test_role:
            try:
                await member.add_roles(test_role, reason=f"Заявка №{self.app_id} принята {interaction.user}")
            except discord.Forbidden:
                return await interaction.response.send_message(
                    "Не удалось выдать роль test. Проверьте права бота и иерархию ролей.", ephemeral=True
                )

        db.execute(
            "UPDATE applications SET status='accepted', reviewed_by=? WHERE id=?",
            (interaction.user.id, self.app_id)
        )
        db.commit()
        await update_application_embed(interaction.guild, self.app_id, "Принята", interaction.user)

        dm_sent = False
        if member:
            try:
                await member.send(f"Ваша заявка №{self.app_id} принята! Вам выдана роль test.")
                dm_sent = True
            except discord.Forbidden:
                pass

        await send_log(
            interaction.guild,
            title=f"Заявка №{self.app_id} • Принята",
            description=f"Заявитель ID: `{row['applicant_id']}`\n"
                        f"Принял: <@{interaction.user.id}>\n"
                        f"Роль test: {'выдана' if member and test_role else 'не выдана — проверьте настройки'}\n"
                        f"ЛС отправлено: {'да' if dm_sent else 'нет'}",
            color=discord.Color.green()
        )
        await interaction.response.send_message("Заявка принята.", ephemeral=True)

    async def reject(self, interaction):
        if not await self.check(interaction):
            return
        row = db_row(self.app_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("Заявка уже обработана.", ephemeral=True)
        await interaction.response.send_modal(RejectModal(self.app_id))

    async def call(self, interaction):
        if not await self.check(interaction):
            return
        row = db_row(self.app_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("Заявка уже обработана.", ephemeral=True)
        await interaction.response.send_message(
            "Выберите голосовой канал для обзвона:",
            view=VoiceChoiceView(self.app_id), ephemeral=True
        )


class MainMenuView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Анкета РП", style=discord.ButtonStyle.secondary, custom_id="menu:rp")
    async def rp(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ApplicationModal("RP"))

    @discord.ui.button(label="Анкета CAPT", style=discord.ButtonStyle.secondary, custom_id="menu:capt")
    async def capt(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ApplicationModal("CAPT"))

    @discord.ui.button(label="Мои заявки", style=discord.ButtonStyle.secondary, custom_id="menu:mine")
    async def mine(self, interaction: discord.Interaction, button: discord.ui.Button):
        rows = db.execute(
            "SELECT id, kind, status, created_at FROM applications "
            "WHERE applicant_id=? ORDER BY id DESC LIMIT 10",
            (interaction.user.id,)
        ).fetchall()
        if not rows:
            return await interaction.response.send_message("У вас пока нет заявок.", ephemeral=True)
        lines = [
            f"№{r['id']} • {r['kind']} • {r['status']} • {r['created_at'][:10]}"
            for r in rows
        ]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)


@bot.event
async def on_ready():
    bot.add_view(MainMenuView())
    rows = db.execute("SELECT id FROM applications WHERE status='pending'").fetchall()
    for row in rows:
        bot.add_view(ReviewView(row["id"]))
    if GUILD_ID:
        guild = discord.Object(id=GUILD_ID)
        bot.tree.copy_global_to(guild=guild)
        await bot.tree.sync(guild=guild)
    else:
        await bot.tree.sync()
    logging.info("Logged in as %s", bot.user)


@bot.tree.command(name="setup_menu", description="Опубликовать главное меню заявок")
@app_commands.guild_only()
async def setup_menu(interaction: discord.Interaction):
    if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.manage_guild:
        return await interaction.response.send_message(
            "Нужны права «Управление сервером».", ephemeral=True
        )
    embed = discord.Embed(
        title="Uncrowned famq • Набор открыт",
        description=(
            "**RP** — набор без откатов.\\n"
            "**CAPT** — принимаются с откатами.\\n\\n"
            "Выберите анкету ниже."
        ),
        color=discord.Color.from_rgb(25, 25, 25)
    )

    # Баннер прикрепляется к сообщению и отображается внутри embed.
    menu_image_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "menu.webp")
    menu_image = discord.File(menu_image_path, filename="menu.webp")
    embed.set_image(url="attachment://menu.webp")
    await interaction.channel.send(
        embed=embed,
        file=menu_image,
        view=MainMenuView()
    )
    await interaction.response.send_message("Главное меню опубликовано.", ephemeral=True)


@bot.tree.command(name="applications", description="Посмотреть заявки конкретного пользователя")
@app_commands.describe(user="Пользователь Discord")
@app_commands.guild_only()
async def applications(interaction: discord.Interaction, user: discord.Member):
    if not isinstance(interaction.user, discord.Member) or not owner_member(interaction.user):
        return await interaction.response.send_message(
            "Команда доступна только own и dep.own.", ephemeral=True
        )

    rows = db.execute(
        """SELECT id, kind, status, created_at, reviewed_by, review_note, answers
           FROM applications WHERE applicant_id=? ORDER BY id DESC LIMIT 20""",
        (user.id,)
    ).fetchall()
    if not rows:
        return await interaction.response.send_message(
            f"Заявок для {user.mention} не найдено.", ephemeral=True
        )

    chunks = []
    for r in rows:
        reviewer = f"<@{r['reviewed_by']}>" if r["reviewed_by"] else "—"
        chunks.append(
            f"**№{r['id']} • {r['kind']} • {r['status']}**\n"
            f"Создана: {r['created_at'][:19]} UTC\n"
            f"Проверил: {reviewer}\n"
            f"Комментарий: {r['review_note'] or '—'}\n{r['answers']}"
        )
    output = "\n\n".join(chunks)
    # Discord message limit is 2000 characters.
    await interaction.response.send_message(output[:1900], ephemeral=True)


if not TOKEN:
    raise RuntimeError("Укажите DISCORD_TOKEN в .env")

if not APPLICATION_CHANNEL_ID or not LOG_CHANNEL_ID or not TEST_ROLE_ID:
    logging.warning("Не все обязательные ID каналов/ролей настроены в .env")

bot.run(TOKEN)
