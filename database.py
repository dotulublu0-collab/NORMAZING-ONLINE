import aiosqlite
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "normazing.db"

async def init_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id INTEGER PRIMARY KEY,
            autorole_id INTEGER DEFAULT 0,
            log_channel_id INTEGER DEFAULT 0,
            application_channel_id INTEGER DEFAULT 0,
            ping_everyone INTEGER DEFAULT 1
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS command_roles (
            guild_id INTEGER NOT NULL,
            command_name TEXT NOT NULL,
            role_id INTEGER NOT NULL,
            PRIMARY KEY (guild_id, command_name, role_id)
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS warnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            moderator_id INTEGER NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.commit()

async def ensure_guild(guild_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
            (guild_id,)
        )
        await db.commit()

async def get_settings(guild_id: int):
    await ensure_guild(guild_id)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,)
        )
        row = await cur.fetchone()
        return dict(row)

async def set_setting(guild_id: int, field: str, value: int):
    allowed = {
        "autorole_id", "log_channel_id",
        "application_channel_id", "ping_everyone"
    }
    if field not in allowed:
        raise ValueError("Недопустимое поле настройки")
    await ensure_guild(guild_id)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE guild_settings SET {field} = ? WHERE guild_id = ?",
            (value, guild_id)
        )
        await db.commit()

async def add_command_role(guild_id: int, command_name: str, role_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO command_roles VALUES (?, ?, ?)",
            (guild_id, command_name.lower(), role_id)
        )
        await db.commit()

async def remove_command_role(guild_id: int, command_name: str, role_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM command_roles WHERE guild_id = ? AND command_name = ? AND role_id = ?",
            (guild_id, command_name.lower(), role_id)
        )
        await db.commit()

async def get_command_roles(guild_id: int, command_name: str):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT role_id FROM command_roles WHERE guild_id = ? AND command_name = ?",
            (guild_id, command_name.lower())
        )
        rows = await cur.fetchall()
        return [r[0] for r in rows]

async def add_warning(guild_id: int, user_id: int, moderator_id: int, reason: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO warnings (guild_id, user_id, moderator_id, reason) VALUES (?, ?, ?, ?)",
            (guild_id, user_id, moderator_id, reason)
        )
        await db.commit()

async def get_warnings(guild_id: int, user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id, moderator_id, reason, created_at FROM warnings "
            "WHERE guild_id = ? AND user_id = ? ORDER BY id DESC LIMIT 20",
            (guild_id, user_id)
        )
        return await cur.fetchall()
