from aiohttp.test_utils import TestClient, TestServer

from app.api import make_app
from app.bot import build_router
from app.config import Settings
from tests.test_api import TOKEN, H, client  # noqa: F401  (fixture)


class Ears:
    """Hears whatever the test says; understanding is left to the ordinary rules."""
    said = ""

    async def transcribe(self, audio, filename="", mime=""):
        return self.said

    async def parse_expenses(self, text, extra):
        return []


async def test_voice(client):  # noqa: F811
    c, db = client
    settings = Settings(bot_token=TOKEN, timezone="Etc/GMT-4", allowed_users=frozenset({5}))
    ears = Ears()
    say = build_router(settings, db, ears).say
    async with TestClient(TestServer(make_app(settings, db, ears, say=say))) as v:
        async def speak(words, kind="audio/webm", size=100):
            ears.said = words
            return await v.post("/api/voice", data=b"0" * size, headers={**H(), "Content-Type": kind})

        got = await (await speak("кофе 8, такси 12")).json()
        assert got["heard"] == "кофе 8, такси 12" and len(got["added"]) == 2 and "Итого" in got["replies"][0]
        got = await (await speak("купить хлеб, молоко")).json()
        assert got["added"] == [] and "хлеб" in got["replies"][0].lower()
        got = await (await speak("на руках 5")).json()
        assert got["replies"]
        assert (await speak("")).status == 422
        assert (await speak("кофе 1", "text/plain")).status == 415
        assert (await speak("кофе 1", size=200_000)).status == 200
        assert (await speak("кофе 1", size=1_000_000)).status == 413
        assert (await v.post("/api/voice", data=b"0")).status == 404
