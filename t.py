import asyncio
from types import SimpleNamespace
from webserver import WebServer
bot = SimpleNamespace(is_ready=lambda: True, guilds=[], latency=0.1, user=None, get_guild=lambda x: None)
ws = WebServer(bot)
async def main():
    r = await ws._handle_index(SimpleNamespace(cookies={}, method="GET", path="/"))
    print(r.status)
asyncio.run(main())
