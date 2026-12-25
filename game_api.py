import os
import aiohttp
from dotenv import load_dotenv

load_dotenv()

class GameAPI:
    """Adapter for a server-provided Amazing CRMP JSON API.

    The game server must expose endpoints and authorize access.
    This module does not scrape private databases or guess player data.
    """
    def __init__(self, config: dict):
        self.config = config.get("game_api", {})
        self.base = os.getenv("GAME_API_BASE", "").rstrip("/")
        self.key = os.getenv("GAME_API_KEY", "")
        self.online_url = self.config.get("online_url", "")
        self.player_url = self.config.get("player_url", "")

    async def _get(self, url: str, params=None):
        if not url:
            raise RuntimeError("Игровой API ещё не настроен. Укажи endpoint в config.json.")
        headers = {}
        if self.key:
            header = self.config.get("api_key_header", "Authorization")
            prefix = self.config.get("api_key_prefix", "Bearer ")
            headers[header] = prefix + self.key
        timeout = aiohttp.ClientTimeout(total=12)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params, headers=headers) as response:
                response.raise_for_status()
                return await response.json()

    async def online(self):
        return await self._get(self.online_url or (self.base + "/online"))

    async def player(self, nickname: str):
        url = self.player_url or (self.base + "/player")
        return await self._get(url, params={"nickname": nickname})
