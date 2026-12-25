
import aiosqlite
from pathlib import Path
from datetime import date

DB_PATH = Path(__file__).parent / "data" / "normazing.db"

async def init_economy():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS economy (
          guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
          coins INTEGER NOT NULL DEFAULT 0, xp INTEGER NOT NULL DEFAULT 0,
          messages INTEGER NOT NULL DEFAULT 0, voice_minutes INTEGER NOT NULL DEFAULT 0,
          last_daily TEXT, last_message_reward INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(guild_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS advent_claims (
          guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, claim_date TEXT NOT NULL,
          reward_type TEXT NOT NULL, reward_amount INTEGER NOT NULL,
          PRIMARY KEY(guild_id,user_id,claim_date)
        );
        CREATE TABLE IF NOT EXISTS shop_purchases (
          id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
          user_id INTEGER NOT NULL, item TEXT NOT NULL, detail TEXT NOT NULL,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS clans (
          guild_id INTEGER NOT NULL, tag TEXT NOT NULL, owner_id INTEGER NOT NULL,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(guild_id,tag)
        );
        CREATE TABLE IF NOT EXISTS clan_members (
          guild_id INTEGER NOT NULL, tag TEXT NOT NULL, user_id INTEGER NOT NULL,
          PRIMARY KEY(guild_id,user_id),
          FOREIGN KEY(guild_id,tag) REFERENCES clans(guild_id,tag)
        );
        """)
        await db.commit()

async def ensure(guild_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO economy(guild_id,user_id) VALUES(?,?)",(guild_id,user_id))
        await db.commit()

async def get_account(guild_id,user_id):
    await ensure(guild_id,user_id)
    async with aiosqlite.connect(DB_PATH) as db:
        cur=await db.execute("SELECT coins,xp,messages,voice_minutes,last_daily,last_message_reward FROM economy WHERE guild_id=? AND user_id=?",(guild_id,user_id))
        return await cur.fetchone()

async def change(guild_id,user_id,coins=0,xp=0,messages=0,voice_minutes=0):
    await ensure(guild_id,user_id)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""UPDATE economy SET coins=MAX(0,coins+?), xp=MAX(0,xp+?),
        messages=messages+?, voice_minutes=voice_minutes+? WHERE guild_id=? AND user_id=?""",
        (coins,xp,messages,voice_minutes,guild_id,user_id))
        await db.commit()

async def set_daily(guild_id,user_id,today):
    await ensure(guild_id,user_id)
    async with aiosqlite.connect(DB_PATH) as db:
        cur=await db.execute("SELECT last_daily FROM economy WHERE guild_id=? AND user_id=?",(guild_id,user_id))
        row=await cur.fetchone()
        if row and row[0]==today: return False
        await db.execute("UPDATE economy SET last_daily=? WHERE guild_id=? AND user_id=?",(today,guild_id,user_id))
        await db.commit()
        return True

async def claim_advent(guild_id,user_id,today,reward_type,amount):
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            await db.execute("INSERT INTO advent_claims VALUES(?,?,?,?,?)",(guild_id,user_id,today,reward_type,amount))
            if reward_type=="coins":
                await db.execute("INSERT OR IGNORE INTO economy(guild_id,user_id) VALUES(?,?)",(guild_id,user_id))
                await db.execute("UPDATE economy SET coins=coins+? WHERE guild_id=? AND user_id=?",(amount,guild_id,user_id))
            else:
                await db.execute("INSERT OR IGNORE INTO economy(guild_id,user_id) VALUES(?,?)",(guild_id,user_id))
                await db.execute("UPDATE economy SET xp=xp+? WHERE guild_id=? AND user_id=?",(amount,guild_id,user_id))
            await db.commit()
            return True
        except Exception:
            return False

async def purchase(guild_id,user_id,item,detail,cost):
    await ensure(guild_id,user_id)
    async with aiosqlite.connect(DB_PATH) as db:
        cur=await db.execute("SELECT coins FROM economy WHERE guild_id=? AND user_id=?",(guild_id,user_id))
        row=await cur.fetchone()
        if not row or row[0]<cost: return False
        await db.execute("UPDATE economy SET coins=coins-? WHERE guild_id=? AND user_id=?",(cost,guild_id,user_id))
        await db.execute("INSERT INTO shop_purchases(guild_id,user_id,item,detail) VALUES(?,?,?,?)",(guild_id,user_id,item,detail))
        await db.commit()
        return True
