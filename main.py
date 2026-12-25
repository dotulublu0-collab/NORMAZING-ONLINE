import os
import random
import re
import aiohttp
import aiosqlite
from datetime import date, datetime, timezone
import json
import logging
import asyncio
from pathlib import Path
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

import database
import economy
from game_api import GameAPI

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")

with open(BASE / "config.json", "r", encoding="utf-8") as f:
    CONFIG = json.load(f)

TOKEN = os.getenv("DISCORD_TOKEN")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    handlers=[
        logging.FileHandler(BASE / "data" / "bot.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger("NORMAZING")

PURPLE = discord.Color.from_rgb(119, 82, 190)

def make_embed(title, description=None):
    e = discord.Embed(title=title, description=description, color=PURPLE)
    e.set_footer(text="NORMAZING ONLINE • AMAZING CRMP")
    return e

async def send_log(guild: discord.Guild, title: str, description: str):
    settings = await database.get_settings(guild.id)
    channel_id = settings.get("log_channel_id") or int(CONFIG.get("default_log_channel_id", 0))
    channel = guild.get_channel(channel_id) if channel_id else None
    if channel:
        try:
            await channel.send(embed=make_embed(title, description))
        except discord.Forbidden:
            log.warning("Нет прав для отправки логов в %s", channel_id)

async def command_allowed(interaction: discord.Interaction, command_name: str) -> bool:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    if interaction.user.guild_permissions.administrator or interaction.user.id == interaction.guild.owner_id:
        return True
    role_ids = await database.get_command_roles(interaction.guild.id, command_name)
    if not role_ids:
        return True  # если роли не настроены, действуют стандартные права команды
    return any(role.id in role_ids for role in interaction.user.roles)

async def require_configured_role(interaction: discord.Interaction, command_name: str) -> bool:
    allowed = await command_allowed(interaction, command_name)
    if not allowed:
        await interaction.response.send_message(
            "У тебя нет роли, которой разрешено использовать эту команду.",
            ephemeral=True
        )
    return allowed

class ApplicationModal(discord.ui.Modal):
    def __init__(self, bot):
        super().__init__(title="Заявка • NORMAZING ONLINE", timeout=600)
        self.bot = bot
        self.applicant = discord.ui.TextInput(
            label="На кого подаётся заявка?",
            placeholder="Игровой ник / Discord-ник",
            max_length=100
        )
        self.age = discord.ui.TextInput(
            label="Сколько лет?",
            placeholder="Укажи возраст",
            max_length=3
        )
        self.position = discord.ui.TextInput(
            label="На какую должность / роль?",
            placeholder="Например: администратор, лидер фракции",
            max_length=100
        )
        self.experience = discord.ui.TextInput(
            label="Опыт",
            placeholder="Расскажи о своём опыте",
            style=discord.TextStyle.paragraph,
            max_length=700
        )
        self.about = discord.ui.TextInput(
            label="Почему именно ты?",
            placeholder="Кратко расскажи о себе",
            style=discord.TextStyle.paragraph,
            max_length=700
        )
        for field in (self.applicant, self.age, self.position, self.experience, self.about):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction):
        settings = await database.get_settings(interaction.guild.id)
        channel_id = settings.get("application_channel_id") or int(CONFIG.get("applications", {}).get("channel_id", 0))
        channel = interaction.guild.get_channel(channel_id) if channel_id else None
        if not channel:
            await interaction.response.send_message(
                "Канал заявок не настроен. Администратор должен выполнить `/settings`.",
                ephemeral=True
            )
            return
        embed = make_embed("НОВАЯ ЗАЯВКА", f"Заявка от {interaction.user.mention}")
        embed.add_field(name="Кандидат", value=str(self.applicant), inline=True)
        embed.add_field(name="Возраст", value=str(self.age), inline=True)
        embed.add_field(name="Должность", value=str(self.position), inline=False)
        embed.add_field(name="Опыт", value=str(self.experience), inline=False)
        embed.add_field(name="О себе", value=str(self.about), inline=False)
        embed.add_field(name="Discord ID", value=str(interaction.user.id), inline=True)
        ping = bool(settings.get("ping_everyone", 1))
        content = "@everyone" if ping else None
        await channel.send(
            content=content,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(everyone=ping, users=False, roles=False)
        )
        await interaction.response.send_message("Твоя заявка отправлена!", ephemeral=True)
        await send_log(interaction.guild, "Заявка отправлена", f"Автор: {interaction.user.mention}\nКанал: {channel.mention}")

class ApplicationView(discord.ui.View):
    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(label="Подать заявку", style=discord.ButtonStyle.primary, emoji="📝", custom_id="normazing:application")
    async def apply(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ApplicationModal(self.bot))

class NormazingBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.moderation = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.game_api = GameAPI(CONFIG)
        self.statuses = [
            "🛡️ Охраняю NORMAZING ONLINE",
            "🤖 ИИ-модерация и помощь игрокам",
            "🎁 Новогодний адвент и экономика",
            "🎮 Amazing CRMP"
        ]
        self.active_quizzes = {}
        self.quiz_questions = [
            ("Сколько будет 12 × 8?", ["A) 86", "B) 96", "C) 108"], "B"),
            ("Столица Японии?", ["A) Токио", "B) Киото", "C) Осака"], "A"),
            ("Какое слово написано без ошибки?", ["A) Превелегия", "B) Привилегия", "C) Привеллигия"], "B"),
            ("Сколько будет 144 ÷ 12?", ["A) 10", "B) 11", "C) 12"], "C"),
            ("Столица Канады?", ["A) Торонто", "B) Оттава", "C) Ванкувер"], "B"),
            ("Какое число простое?", ["A) 21", "B) 27", "C) 29"], "C")
        ]
        self.status_index = 0

    async def setup_hook(self):
        await database.init_db()
        await economy.init_economy()
        self.add_view(ApplicationView(self))
        await self.tree.sync()
        self.status_cycle.start()
        self.quiz_cycle.start()
        self.voice_rewards.start()
        log.info("Команды синхронизированы.")

    async def on_ready(self):
        log.info("Запущен как %s (%s)", self.user, self.user.id)

    @tasks.loop(seconds=30)
    async def status_cycle(self):
        text = self.statuses[self.status_index]
        self.status_index = (self.status_index + 1) % len(self.statuses)
        await self.change_presence(
            status=discord.Status.online,
            activity=discord.Activity(type=discord.ActivityType.watching, name=text)
        )

    @status_cycle.before_loop
    async def before_status_cycle(self):
        await self.wait_until_ready()

    async def on_member_join(self, member):
        settings = await database.get_settings(member.guild.id)
        role_id = settings.get("autorole_id", 0)
        role = member.guild.get_role(role_id) if role_id else None
        if role:
            try:
                await member.add_roles(role, reason="NORMAZING ONLINE: автоматическая роль")
                await send_log(member.guild, "Выдана автороль", f"Участник: {member.mention}\nРоль: {role.mention}")
            except discord.Forbidden:
                await send_log(member.guild, "Ошибка автороли", "Боту не хватает прав или его роль ниже назначаемой.")
        await send_log(member.guild, "Участник присоединился", f"{member.mention} (`{member.id}`)")

    async def on_member_remove(self, member):
        await send_log(member.guild, "Участник покинул сервер", f"{member} (`{member.id}`)")

    async def on_message(self, message):
        if message.author.bot or not message.guild:
            return
        special = CONFIG.get("special_mention", {})
        if special.get("enabled", True) and isinstance(message.author, discord.Member):
            target_id = int(special.get("target_user_id", 0) or 0)
            target = message.guild.get_member(target_id) if target_id else None
            if not target:
                target = discord.utils.find(lambda member: member.name.lower() == "mamky4" or member.display_name.lower() == "mamky4", message.guild.members)
            text_ping = bool(re.search(r"(?i)(?:^|\s)@mamky4\b", message.content))
            actual_ping = any(user.name.lower() == "mamky4" for user in message.mentions) or bool(target and target in message.mentions)
            if (actual_ping or text_ping) and message.author.id != (target.id if target else 0):
                if not (message.author.guild_permissions.administrator or message.author.guild_permissions.moderate_members):
                    try:
                        await message.author.timeout(timedelta(minutes=5), reason="не пингуй я занят")
                        await message.reply("Тайм-аут на 5 минут. Причина: не пингуй я занят", mention_author=False)
                        await send_log(message.guild, "Автоматический тайм-аут", f"Участник: {message.author.mention}\nПричина: не пингуй я занят")
                    except discord.Forbidden:
                        log.warning("Не удалось выдать специальный тайм-аут.")

        active = self.active_quizzes.get(message.guild.id)
        if active and message.channel.id == active["channel_id"]:
            answer = message.content.strip().upper()
            if answer in ("A", "B", "C"):
                if answer == active["answer"]:
                    self.active_quizzes.pop(message.guild.id, None)
                    await economy.change(message.guild.id, message.author.id, coins=35, xp=20)
                    await message.reply(f"Верно, {message.author.mention}! Награда: 35 монет и 20 XP.", mention_author=False)
                else:
                    await message.add_reaction("❌")

        await economy.change(message.guild.id, message.author.id, messages=1)
        account = await economy.get_account(message.guild.id, message.author.id)
        now_ts = int(datetime.now(timezone.utc).timestamp())
        cooldown = int(CONFIG.get("economy", {}).get("message_cooldown_seconds", 60))
        if now_ts - int(account[5] or 0) >= cooldown:
            await economy.change(message.guild.id, message.author.id,
                coins=int(CONFIG.get("economy", {}).get("message_coins", 2)),
                xp=int(CONFIG.get("economy", {}).get("message_xp", 5)))
            async with aiosqlite.connect(economy.DB_PATH) as db:
                await db.execute("UPDATE economy SET last_message_reward=? WHERE guild_id=? AND user_id=?",
                                 (now_ts, message.guild.id, message.author.id))
                await db.commit()
            await self.award_level_role(message.author)

        await self.ai_moderate(message)
        replied_to_bot = False
        if message.reference and message.reference.message_id:
            try:
                ref = await message.channel.fetch_message(message.reference.message_id)
                replied_to_bot = bool(self.user and ref.author.id == self.user.id)
            except (discord.NotFound, discord.HTTPException):
                pass
        if self.user and (self.user in message.mentions or replied_to_bot):
            await self.ai_answer(message)
        await self.process_commands(message)

    async def award_level_role(self, member):
        row = await economy.get_account(member.guild.id, member.id)
        level = min(99, row[1] // 100 + 1)
        milestones = {10: 1584464187084509244, 50: 1584464194571468820, 99: 1584464202867679432}
        reached = [lvl for lvl in milestones if level >= lvl]
        if not reached:
            return
        highest = max(reached)
        role = member.guild.get_role(milestones[highest])
        if not role:
            return
        old_roles = [member.guild.get_role(rid) for lvl, rid in milestones.items() if lvl != highest]
        old_roles = [r for r in old_roles if r and r in member.roles]
        try:
            if old_roles:
                await member.remove_roles(*old_roles, reason="Обновление награды за уровень")
            if role not in member.roles:
                await member.add_roles(role, reason=f"Достигнут уровень {highest}")
        except discord.Forbidden:
            log.warning("Не удалось выдать уровеньную роль пользователю %s", member.id)

    async def ai_moderate(self, message):
        cfg = CONFIG.get("ai", {})
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not cfg.get("enabled", True) or len(message.content.strip()) < 3:
            return
        content = message.content.strip()
        spam = (len(content) > 1500 or (len(content) > 80 and len(set(content)) <= 5)
                or len(re.findall(r"https?://", content, re.I)) >= 5)
        flagged, category = spam, "спам/флуд" if spam else ""
        if key:
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
                    async with session.post("https://api.openai.com/v1/moderations",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"model": cfg.get("moderation_model", "omni-moderation-latest"), "input": content[:4000]}) as resp:
                        if resp.status == 200:
                            result = (await resp.json()).get("results", [{}])[0]
                            scores = result.get("category_scores", {})
                            severe = [(n,s) for n,s in scores.items()
                                if n in ("harassment", "harassment_threatening", "hate", "hate_threatening",
                                         "violence", "violence_graphic", "sexual/minors") and float(s) >= 0.92]
                            if severe:
                                flagged, category = True, ", ".join(n for n,_ in severe[:3])
                        else:
                            log.warning("OpenAI moderation HTTP %s", resp.status)
            except Exception as exc:
                log.warning("AI moderation unavailable: %s", exc)
        if not flagged or not isinstance(message.author, discord.Member):
            return
        member = message.author
        if member.guild_permissions.administrator or member.guild_permissions.moderate_members:
            return
        duration = 5 if category == "спам/флуд" else 10
        try:
            await member.timeout(timedelta(minutes=duration), reason=f"Автомодерация NORMAZING: {category}")
            await message.delete()
            await send_log(message.guild, "Автомодерация: нарушение",
                f"Участник: {member.mention}\nКатегория: {category}\nНаказание: тайм-аут {duration} мин.")
            await self.notify_serious(message.guild, member, category, duration, message.jump_url)
        except discord.Forbidden:
            log.warning("Недостаточно прав для автомодерации.")

    async def notify_serious(self, guild, member, category, duration, jump_url):
        channel = guild.get_channel(int(CONFIG.get("ai", {}).get("serious_log_channel_id", 0)))
        if not channel:
            return
        mentions = []
        for name in ("mamky4", "mark03720", "filat_hardov"):
            found = discord.utils.find(lambda m: m.name.lower() == name.lower(), guild.members)
            mentions.append(found.mention if found else f"@{name}")
        embed = make_embed("🚨 СЕРЬЁЗНОЕ НАРУШЕНИЕ")
        embed.add_field(name="Участник", value=f"{member.mention} (`{member.id}`)", inline=False)
        embed.add_field(name="Нарушение", value=category, inline=True)
        embed.add_field(name="Наказание", value=f"Тайм-аут {duration} мин.", inline=True)
        embed.add_field(name="Сообщение", value=f"[Открыть]({jump_url})", inline=False)
        await channel.send(" ".join(mentions), embed=embed,
            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))

    async def ai_answer(self, message):
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            await message.reply("ИИ-помощник пока не подключён: добавь OPENAI_API_KEY в .env.", mention_author=False)
            return
        prompt = re.sub(r"<@!?\d+>", "", message.content).strip() or "Привет! Чем можешь помочь?"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as session:
                async with session.post("https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": CONFIG.get("ai", {}).get("model", "gpt-4o-mini"),
                          "messages":[
                            {"role":"system","content":"Ты дружелюбный русскоязычный помощник Discord-сервера NORMAZING ONLINE по Amazing CRMP. Отвечай кратко и полезно. Не выдумывай правила и игровые данные."},
                            {"role":"user","content":prompt[:3000]}],"max_tokens":500}) as resp:
                    data = await resp.json()
                    if resp.status != 200:
                        raise RuntimeError(data.get("error",{}).get("message",f"HTTP {resp.status}"))
                    answer = data["choices"][0]["message"]["content"].strip()
            for i in range(0,len(answer),1900):
                await message.reply(answer[i:i+1900], mention_author=False)
        except Exception as exc:
            log.warning("AI answer error: %s", exc)
            await message.reply("Не удалось получить ответ ИИ. Попробуй позже.", mention_author=False)

    @tasks.loop(minutes=30)
    async def quiz_cycle(self):
        await self.wait_until_ready()
        channel_id = int(CONFIG.get("quiz", {}).get("channel_id", 1585836640125849742))
        for guild in self.guilds:
            channel = guild.get_channel(channel_id)
            if channel:
                question, options, answer = random.choice(self.quiz_questions)
                self.active_quizzes[guild.id] = {"channel_id":channel_id,"answer":answer}
                embed = make_embed("🧠 ВИКТОРИНА NORMAZING", question)
                embed.description += "\n\n" + "\n".join(options) + "\n\nОтветь: **A**, **B** или **C**. Первый правильный ответ получит 35 монет и 20 XP."
                await channel.send(embed=embed)

    @tasks.loop(minutes=1)
    async def voice_rewards(self):
        await self.wait_until_ready()
        cfg = CONFIG.get("economy", {})
        for guild in self.guilds:
            for channel in guild.voice_channels:
                for member in channel.members:
                    if member.bot or member.voice is None or member.voice.afk or member.voice.self_deaf or member.voice.deaf:
                        continue
                    await economy.change(guild.id, member.id,
                        coins=int(cfg.get("voice_coins_per_minute",1)),
                        xp=int(cfg.get("voice_xp_per_minute",2)), voice_minutes=1)
                    await self.award_level_role(member)

bot = NormazingBot()

@bot.tree.command(name="help", description="Показать список команд NORMAZING ONLINE")
async def help_command(interaction: discord.Interaction):
    e = make_embed("NORMAZING ONLINE • СПРАВКА", "Команды игрового сообщества Amazing CRMP.")
    e.add_field(name="Игровая информация", value="`/online` — онлайн сервера\n`/player` — информация об игроке", inline=False)
    e.add_field(name="Заявки", value="`/applications` — открыть форму заявки", inline=False)
    e.add_field(name="Защита и настройки", value="`/security` — состояние защиты\n`/settings` — настройки бота\n`/autorole` — настройка автороли", inline=False)
    e.add_field(name="Логи", value="`/logs_set` — назначить канал\n`/logs_list` — список каналов логов\n`/logs_create` — создать канал", inline=False)
    e.add_field(name="Доступ", value="`/commands` — настройка доступа к командам", inline=False)
    e.add_field(name="Экономика", value="`/balance`, `/daily`, `/pay`, `/shop`, `/buy`, `/advent`, `/clan_create`, `/profile`", inline=False)
    e.add_field(name="ИИ", value="Упомяни бота или ответь на его сообщение, чтобы задать вопрос.", inline=False)
    await interaction.response.send_message(embed=e, ephemeral=True)

@bot.tree.command(name="online", description="Показать онлайн Amazing CRMP")
async def online(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        data = await bot.game_api.online()
        e = make_embed("AMAZING CRMP • ONLINE")
        if isinstance(data, dict):
            for key, value in list(data.items())[:20]:
                e.add_field(name=str(key)[:256], value=str(value)[:1024], inline=True)
        else:
            e.description = str(data)[:4000]
        await interaction.followup.send(embed=e, ephemeral=True)
    except Exception as exc:
        await interaction.followup.send(
            f"Игровой API пока не подключён или недоступен: `{str(exc)[:500]}`",
            ephemeral=True
        )

@bot.tree.command(name="player", description="Получить информацию об игроке Amazing CRMP")
@app_commands.describe(nickname="Игровой ник игрока")
async def player(interaction: discord.Interaction, nickname: str):
    await interaction.response.defer(ephemeral=True)
    try:
        data = await bot.game_api.player(nickname)
        e = make_embed(f"ИГРОК • {nickname}")
        if isinstance(data, dict):
            for key, value in list(data.items())[:20]:
                e.add_field(name=str(key)[:256], value=str(value)[:1024], inline=True)
        else:
            e.description = str(data)[:4000]
        await interaction.followup.send(embed=e, ephemeral=True)
    except Exception as exc:
        await interaction.followup.send(
            f"Данные игрока недоступны: `{str(exc)[:500]}`. Проверь подключение игрового API.",
            ephemeral=True
        )

@bot.tree.command(name="applications", description="Открыть форму подачи заявки")
async def applications(interaction: discord.Interaction):
    e = make_embed("ЗАЯВКИ", "Нажми кнопку ниже и заполни форму. После отправки заявка появится в настроенном канале.")
    await interaction.response.send_message(embed=e, view=ApplicationView(bot), ephemeral=True)

@bot.tree.command(name="security", description="Показать состояние защиты Discord-сервера")
async def security(interaction: discord.Interaction):
    if not await require_configured_role(interaction, "security"):
        return
    e = make_embed("NORMAZING SECURITY", "Состояние доступных модулей.")
    e.add_field(name="Anti-Raid", value="🟡 Базовые события входа фиксируются", inline=False)
    e.add_field(name="Anti-Nuke", value="🟡 Журналирование; автоматические откаты не включены", inline=False)
    e.add_field(name="Anti-Spam / Anti-Link", value="🟡 Требуют отдельной настройки правил", inline=False)
    e.add_field(name="Autorole", value="🟢 Доступна настройка", inline=False)
    e.add_field(name="Важно", value="Это панель состояния текущей сборки, а не обещание полной защиты от всех атак.", inline=False)
    await interaction.response.send_message(embed=e, ephemeral=True)

@bot.tree.command(name="settings", description="Открыть настройки NORMAZING ONLINE на сервере")
@app_commands.checks.has_permissions(manage_guild=True)
async def settings(interaction: discord.Interaction):
    s = await database.get_settings(interaction.guild.id)
    role = interaction.guild.get_role(s["autorole_id"]) if s["autorole_id"] else None
    channel = interaction.guild.get_channel(s["log_channel_id"]) if s["log_channel_id"] else None
    app_channel = interaction.guild.get_channel(s["application_channel_id"]) if s["application_channel_id"] else None
    e = make_embed("НАСТРОЙКИ СЕРВЕРА")
    e.add_field(name="Автороль", value=role.mention if role else "Не назначена", inline=False)
    e.add_field(name="Канал логов", value=channel.mention if channel else "Не назначен", inline=False)
    e.add_field(name="Канал заявок", value=app_channel.mention if app_channel else "Не назначен", inline=False)
    e.add_field(name="@everyone для заявок", value="Включено" if s["ping_everyone"] else "Выключено", inline=False)
    e.set_footer(text="Настройки: /autorole, /logs_set, /applications_channel, /applications_ping")
    await interaction.response.send_message(embed=e, ephemeral=True)

@bot.tree.command(name="autorole", description="Назначить роль, выдаваемую при входе")
@app_commands.describe(role_id="ID Discord-роли; 0 отключает автороль")
@app_commands.checks.has_permissions(manage_roles=True)
async def autorole(interaction: discord.Interaction, role_id: str):
    try:
        rid = int(role_id)
    except ValueError:
        await interaction.response.send_message("Укажи числовой ID роли.", ephemeral=True)
        return
    role = interaction.guild.get_role(rid) if rid else None
    if rid and not role:
        await interaction.response.send_message("Роль с таким ID не найдена на сервере.", ephemeral=True)
        return
    if role and role >= interaction.guild.me.top_role:
        await interaction.response.send_message("Перемести роль бота выше назначаемой роли.", ephemeral=True)
        return
    await database.set_setting(interaction.guild.id, "autorole_id", rid)
    await interaction.response.send_message(
        f"Автороль установлена: {role.mention}" if role else "Автороль отключена.",
        ephemeral=True
    )

@bot.tree.command(name="logs_set", description="Назначить канал для логов")
@app_commands.checks.has_permissions(manage_guild=True)
async def logs_set(interaction: discord.Interaction, channel: discord.TextChannel):
    await database.set_setting(interaction.guild.id, "log_channel_id", channel.id)
    await interaction.response.send_message(f"Канал логов назначен: {channel.mention}", ephemeral=True)

@bot.tree.command(name="logs_list", description="Показать каналы, настроенные для логов")
async def logs_list(interaction: discord.Interaction):
    if not await require_configured_role(interaction, "logs_list"):
        return
    s = await database.get_settings(interaction.guild.id)
    channel = interaction.guild.get_channel(s["log_channel_id"]) if s["log_channel_id"] else None
    e = make_embed("КАНАЛЫ ЛОГОВ")
    e.description = f"Основной канал: {channel.mention if channel else 'Не назначен'}"
    await interaction.response.send_message(embed=e, ephemeral=True)

@bot.tree.command(name="logs_create", description="Создать канал логов сервера")
@app_commands.checks.has_permissions(manage_channels=True)
async def logs_create(interaction: discord.Interaction, name: str):
    clean = "".join(c.lower() if c.isalnum() or c in "-_" else "-" for c in name)[:90].strip("-")
    if not clean:
        await interaction.response.send_message("Укажи корректное название канала.", ephemeral=True)
        return
    channel = await interaction.guild.create_text_channel(
        clean,
        reason="Создание канала логов NORMAZING ONLINE"
    )
    await database.set_setting(interaction.guild.id, "log_channel_id", channel.id)
    await interaction.response.send_message(f"Канал логов создан и назначен: {channel.mention}", ephemeral=True)

@bot.tree.command(name="applications_channel", description="Назначить канал для публикации заявок")
@app_commands.checks.has_permissions(manage_guild=True)
async def applications_channel(interaction: discord.Interaction, channel: discord.TextChannel):
    await database.set_setting(interaction.guild.id, "application_channel_id", channel.id)
    await interaction.response.send_message(f"Канал заявок назначен: {channel.mention}", ephemeral=True)

@bot.tree.command(name="applications_ping", description="Включить или отключить @everyone при заявках")
@app_commands.checks.has_permissions(manage_guild=True)
async def applications_ping(interaction: discord.Interaction, enabled: bool):
    await database.set_setting(interaction.guild.id, "ping_everyone", int(enabled))
    await interaction.response.send_message(
        f"Упоминание @everyone при новых заявках: {'включено' if enabled else 'выключено'}.",
        ephemeral=True
    )

@bot.tree.command(name="commands", description="Настроить доступ к команде через Discord-роль")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.describe(action="add или remove", command_name="Имя команды без /", role="Роль Discord")
async def commands_config(interaction: discord.Interaction, action: str, command_name: str, role: discord.Role):
    action = action.lower()
    if action == "add":
        await database.add_command_role(interaction.guild.id, command_name, role.id)
        msg = f"Роль {role.mention} добавлена к доступу команды `/{command_name}`."
    elif action == "remove":
        await database.remove_command_role(interaction.guild.id, command_name, role.id)
        msg = f"Роль {role.mention} удалена из доступа команды `/{command_name}`."
    else:
        msg = "Действие должно быть `add` или `remove`."
    await interaction.response.send_message(msg, ephemeral=True)

@bot.tree.command(name="timeout", description="Выдать участнику тайм-аут")
@app_commands.checks.has_permissions(moderate_members=True)
async def timeout_cmd(interaction: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 1, 40320], reason: str = "Не указана"):
    if member.top_role >= interaction.user.top_role and interaction.user.id != interaction.guild.owner_id:
        await interaction.response.send_message("Нельзя выдать тайм-аут участнику с равной или более высокой ролью.", ephemeral=True)
        return
    await member.timeout(timedelta(minutes=minutes), reason=reason)
    await interaction.response.send_message(f"Тайм-аут для {member.mention}: {minutes} мин. Причина: {reason}", ephemeral=True)
    await send_log(interaction.guild, "Выдан тайм-аут", f"Участник: {member.mention}\nМодератор: {interaction.user.mention}\nПричина: {reason}")

@bot.tree.command(name="warn", description="Выдать предупреждение участнику")
@app_commands.checks.has_permissions(moderate_members=True)
async def warn(interaction: discord.Interaction, member: discord.Member, reason: str):
    await database.add_warning(interaction.guild.id, member.id, interaction.user.id, reason)
    await interaction.response.send_message(f"Предупреждение выдано {member.mention}. Причина: {reason}", ephemeral=True)
    await send_log(interaction.guild, "Предупреждение", f"Участник: {member.mention}\nМодератор: {interaction.user.mention}\nПричина: {reason}")

@bot.tree.command(name="warnings", description="Посмотреть предупреждения участника")
@app_commands.checks.has_permissions(moderate_members=True)
async def warnings(interaction: discord.Interaction, member: discord.Member):
    rows = await database.get_warnings(interaction.guild.id, member.id)
    e = make_embed(f"ПРЕДУПРЕЖДЕНИЯ • {member}")
    e.description = "\n".join([f"**#{r[0]}** — {r[2]} (модератор ID: {r[1]}, {r[3]})" for r in rows]) or "Предупреждений нет."
    await interaction.response.send_message(embed=e, ephemeral=True)


@bot.tree.command(name="balance", description="Посмотреть баланс, XP и статистику")
async def balance_cmd(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    row = await economy.get_account(interaction.guild.id, member.id)
    coins, xp, messages, voice_minutes = row[:4]
    level = min(99, xp // 100 + 1)
    e = make_embed(f"💰 БАЛАНС • {member.display_name}")
    e.add_field(name="Монеты", value=f"🪙 {coins}", inline=True)
    e.add_field(name="Уровень", value=f"⭐ {level}", inline=True)
    e.add_field(name="XP", value=f"{xp % 100}/100 до следующего уровня", inline=True)
    e.add_field(name="Сообщения", value=str(messages), inline=True)
    e.add_field(name="Время в voice", value=f"{voice_minutes} мин.", inline=True)
    await interaction.response.send_message(embed=e, ephemeral=True)

@bot.tree.command(name="daily", description="Получить ежедневную награду")
async def daily_cmd(interaction: discord.Interaction):
    amount = random.randint(100,250)
    if not await economy.set_daily(interaction.guild.id, interaction.user.id, date.today().isoformat()):
        await interaction.response.send_message("Ты уже забрал ежедневную награду сегодня. Возвращайся завтра!", ephemeral=True)
        return
    await economy.change(interaction.guild.id, interaction.user.id, coins=amount)
    await interaction.response.send_message(f"🎁 Ежедневная награда: **{amount} монет**!", ephemeral=True)

@bot.tree.command(name="pay", description="Перевести монеты участнику")
async def pay_cmd(interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int,1,1000000]):
    if member.bot or member.id == interaction.user.id:
        await interaction.response.send_message("Нельзя переводить монеты себе или ботам.", ephemeral=True)
        return
    row = await economy.get_account(interaction.guild.id, interaction.user.id)
    if row[0] < amount:
        await interaction.response.send_message("Недостаточно монет.", ephemeral=True)
        return
    await economy.change(interaction.guild.id, interaction.user.id, coins=-amount)
    await economy.change(interaction.guild.id, member.id, coins=amount)
    await interaction.response.send_message(f"Переведено {amount} 🪙 участнику {member.mention}.", ephemeral=True)

@bot.tree.command(name="advent", description="Забрать подарок из новогоднего адвент-календаря")
async def advent_cmd(interaction: discord.Interaction):
    cfg = CONFIG.get("advent", {})
    today = date.today()
    if not cfg.get("enabled", True) or today.month != 12 or not (1 <= today.day <= 31):
        await interaction.response.send_message("Новогодний адвент сейчас закрыт. Он доступен с 1 по 31 декабря.", ephemeral=True)
        return
    kind = random.choices(["coins","xp"],weights=[65,35])[0]
    amount = random.randint(50,350) if kind=="coins" else random.randint(15,100)
    ok = await economy.claim_advent(interaction.guild.id, interaction.user.id, today.isoformat(), kind, amount)
    if not ok:
        await interaction.response.send_message("🎄 Ты уже забрал подарок сегодня!", ephemeral=True)
        return
    reward = f"{amount} монет 🪙" if kind=="coins" else f"{amount} XP ⭐"
    await interaction.response.send_message(f"🎁 Твой подарок адвент-календаря: **{reward}**!", ephemeral=True)

@bot.tree.command(name="shop", description="Посмотреть магазин NORMAZING")
async def shop_cmd(interaction: discord.Interaction):
    e = make_embed("🛒 МАГАЗИН NORMAZING", "Покупки оплачиваются монетами. Используй `/buy`.")
    e.add_field(name="Цвет ника", value="`/buy color #RRGGBB` — 500 монет", inline=False)
    e.add_field(name="Клан-тег", value="`/clan_create TAG` — 1500 монет", inline=False)
    e.add_field(name="Ежедневная награда", value="`/daily` — 100–250 монет раз в день", inline=False)
    e.add_field(name="Адвент", value="`/advent` — случайные монеты или XP в декабре", inline=False)
    await interaction.response.send_message(embed=e, ephemeral=True)

@bot.tree.command(name="buy", description="Купить цвет ника в магазине")
@app_commands.describe(item="Пока доступен товар color", value="Цвет в формате #RRGGBB")
async def buy_cmd(interaction: discord.Interaction, item: str, value: str):
    if item.lower() != "color" or not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        await interaction.response.send_message("Использование: `/buy color #RRGGBB`.", ephemeral=True)
        return
    cost=500
    if not await economy.purchase(interaction.guild.id, interaction.user.id, "color", value.upper(), cost):
        await interaction.response.send_message(f"Нужно {cost} монет или больше.", ephemeral=True)
        return
    color = discord.Color(int(value[1:],16))
    role = discord.utils.find(lambda r: r.name == f"Цвет {value.upper()}", interaction.guild.roles)
    try:
        if role is None:
            role = await interaction.guild.create_role(name=f"Цвет {value.upper()}", colour=color,
                reason="Покупка цвета ника в магазине NORMAZING")
        # Remove previous purchased color roles.
        for old in interaction.user.roles:
            if old.name.startswith("Цвет #") and old != role:
                await interaction.user.remove_roles(old, reason="Смена цвета ника")
        await interaction.user.add_roles(role, reason="Покупка цвета ника")
        await interaction.response.send_message(f"Цвет ника изменён на **{value.upper()}**.", ephemeral=True)
    except discord.Forbidden:
        await economy.change(interaction.guild.id, interaction.user.id, coins=cost)
        await interaction.response.send_message("Не удалось назначить роль. Проверь права и позицию роли бота; монеты возвращены.", ephemeral=True)

@bot.tree.command(name="clan_create", description="Создать клан-тег за 1500 монет")
async def clan_create(interaction: discord.Interaction, tag: str):
    tag = re.sub(r"[^A-Za-zА-Яа-я0-9_]", "", tag).upper()[:5]
    if len(tag)<2:
        await interaction.response.send_message("Тег должен содержать 2–5 букв или цифр.", ephemeral=True)
        return
    cost=1500
    row=await economy.get_account(interaction.guild.id,interaction.user.id)
    if row[0]<cost:
        await interaction.response.send_message(f"Создание тега стоит {cost} монет.",ephemeral=True)
        return
    async with aiosqlite.connect(economy.DB_PATH) as db:
        cur=await db.execute("SELECT 1 FROM clans WHERE guild_id=? AND tag=?",(interaction.guild.id,tag))
        if await cur.fetchone():
            await interaction.response.send_message("Такой клан-тег уже занят.",ephemeral=True)
            return
        cur=await db.execute("SELECT tag FROM clan_members WHERE guild_id=? AND user_id=?",(interaction.guild.id,interaction.user.id))
        if await cur.fetchone():
            await interaction.response.send_message("Ты уже состоишь в клане.",ephemeral=True)
            return
        await db.execute("INSERT INTO clans(guild_id,tag,owner_id) VALUES(?,?,?)",(interaction.guild.id,tag,interaction.user.id))
        await db.execute("INSERT INTO clan_members(guild_id,tag,user_id) VALUES(?,?,?)",(interaction.guild.id,tag,interaction.user.id))
        await db.commit()
    await economy.change(interaction.guild.id,interaction.user.id,coins=-cost)
    nick = interaction.user.display_name
    new_nick = f"[{tag}] {nick}"[:32]
    try:
        await interaction.user.edit(nick=new_nick, reason="Создание клан-тега")
        await interaction.response.send_message(f"Клан-тег **[{tag}]** создан и применён к нику.",ephemeral=True)
    except discord.Forbidden:
        await interaction.response.send_message(f"Клан **[{tag}]** создан, но бот не смог изменить ник из-за прав.",ephemeral=True)

@bot.tree.command(name="profile", description="Показать профиль участника")
async def profile_cmd(interaction: discord.Interaction, member: discord.Member = None):
    member=member or interaction.user
    row=await economy.get_account(interaction.guild.id,member.id)
    coins,xp,messages,voice_minutes=row[:4]
    level=min(99,xp//100+1)
    joined=member.joined_at
    tenure=(datetime.now(timezone.utc)-joined).days if joined else 0
    e=make_embed(f"👤 ПРОФИЛЬ • {member.display_name}")
    e.add_field(name="Уровень",value=str(level),inline=True)
    e.add_field(name="XP",value=f"{xp%100}/100",inline=True)
    e.add_field(name="Баланс",value=f"{coins} 🪙",inline=True)
    e.add_field(name="Сообщений",value=str(messages),inline=True)
    e.add_field(name="В voice",value=f"{voice_minutes//60} ч. {voice_minutes%60} мин.",inline=True)
    e.add_field(name="На сервере",value=f"{tenure} дней",inline=True)
    await interaction.response.send_message(embed=e,ephemeral=True)


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        message = "У тебя недостаточно Discord-разрешений для этой команды."
    elif isinstance(error, app_commands.CommandOnCooldown):
        message = "Подожди немного перед повторным использованием команды."
    else:
        log.exception("Ошибка slash-команды", exc_info=error)
        message = "При выполнении команды произошла ошибка. Проверь права бота и настройки."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)

if __name__ == "__main__":
    if not TOKEN or TOKEN == "PASTE_BOT_TOKEN_HERE":
        raise SystemExit("Заполни DISCORD_TOKEN в файле .env (скопируй .env.example).")
    bot.run(TOKEN)
