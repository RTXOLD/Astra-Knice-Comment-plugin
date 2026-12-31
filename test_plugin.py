import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch
from types import SimpleNamespace
import game_window as win
from main import Commentator, Rhythm, plugin_pb2

GAME = (1, 2, r"G:\SteamLibrary\steamapps\common\Terraria\Terraria.exe")
OTHER = (2, 3, r"C:\Office\browser.exe")


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.p = Commentator()
        self.p.host = AsyncMock()
        self.p.host.send_chat_message = Mock(side_effect=self.reply)
        self.answer = "GAME: Вот это прыжок!"
        self.p.host.speak.return_value = SimpleNamespace(outcome=plugin_pb2.PLUGIN_SPEECH_OUTCOME_SPOKEN)
        self.window = self.enterContext(patch("main.foreground", return_value=GAME))
        self.enterContext(patch("main.input_stamp", return_value=42))

    async def reply(self, text, voice_enabled):
        self.assertFalse(voice_enabled)
        self.assertIn("Terraria", text)
        self.assertNotIn("SteamLibrary", text)
        yield plugin_pb2.PluginChatChunk(text=self.answer[:3])
        yield plugin_pb2.PluginChatChunk(text=self.answer[3:])
        yield plugin_pb2.PluginChatChunk(done=True)

    def test_paths(self):
        self.assertTrue(win.allowed(GAME[2], {}))
        self.assertFalse(win.allowed(GAME[2], {"known": False, "auto_detect": False}))
        for path in (OTHER[2], r"C:\Terraria.exe", GAME[2].replace("Terraria.exe", "Launcher.exe"),
                     r"G:\SteamLibrary\steamapps\common\Blender\blender.exe"):
            self.assertFalse(win.allowed(path, {}))
        self.assertTrue(win.allowed(r"C:\Games\Demo.exe", {"games": r"D:\A.exe; C:\games\demo.exe"}))

    def test_idle_cooldown(self):
        r = Rhythm()
        for i in range(60):
            r.observe(i / 2, 0)
        self.assertIsNone(r.event(30, 0))
        for i in range(10):
            r.observe(30 + i / 2, i+1)
        self.assertEqual(r.event(35, 0), "start")
        r.first = False
        self.assertIsNone(r.event(35, 40))
        self.assertEqual(r.event(35, 0), "burst")
        for i in range(60):
            r.observe(35 + i / 2, 10)
        for i in range(4):
            r.observe(65 + i / 2, i+11)
        self.assertEqual(r.event(67, 0), "resume")

    async def test_skip(self):
        await self.p.tick()
        self.p.rhythm.last = asyncio.get_running_loop().time()
        for self.answer in ("SKIP", "NO_SCREEN", "Я не вижу экран", "GAME: SKIP", "GAME: " + "А"*181):
            await self.p.react(GAME, 90)
        self.p.host.speak.assert_not_called()

    async def test_error(self):
        async def error(*args, **kwargs):
            yield plugin_pb2.PluginChatChunk(text="GAME: Ошибка")
            yield plugin_pb2.PluginChatChunk(error="refused")
        self.p.host.send_chat_message.side_effect = error
        await self.p.react(GAME, 90)
        self.p.host.speak.assert_not_called()
        self.assertIn("send_chat_message", self.p.last_result)

    async def test_sdk(self):
        self.assertEqual(len(await self.p.list_tools()), 3)
        await self.p.on_start()
        await asyncio.sleep(.01)
        await self.p.on_shutdown()
        self.assertTrue(self.p.monitor.done())

    async def test_inactive(self):
        self.window.return_value = OTHER
        await self.p.tick()
        self.assertIsNone(self.p.target)
        await self.p.react(GAME, 90)
        self.p.host.speak.assert_not_called()

    async def test_late_answer(self):
        await self.p.tick()
        self.p.rhythm.last = asyncio.get_running_loop().time()
        async def late(*args, **kwargs):
            self.window.return_value = OTHER
            yield plugin_pb2.PluginChatChunk(text="GAME: Победа!")
            yield plugin_pb2.PluginChatChunk(done=True)
        self.p.host.send_chat_message.side_effect = late
        await self.p.react(GAME, 90)
        self.p.host.speak.assert_not_called()

    async def test_cancel_chat(self):
        await self.p.tick()
        async def slow(*args, **kwargs):
            await asyncio.sleep(10)
            yield plugin_pb2.PluginChatChunk(done=True)
        self.p.host.send_chat_message.side_effect = slow
        job = self.p.job = asyncio.create_task(self.p.react(GAME, 90))
        await asyncio.sleep(.01)
        self.window.return_value = OTHER
        await self.p.tick()
        self.assertTrue(job.cancelled())
        self.p.host.speak.assert_not_called()

    async def test_switch(self):
        await self.p.tick()
        self.p.rhythm.last = asyncio.get_running_loop().time()
        async def hold(text):
            await asyncio.sleep(10)
        self.p.host.speak.side_effect = hold
        self.p.job = asyncio.create_task(self.p.react(GAME, 90))
        await asyncio.sleep(.01)
        self.p.host.speak.assert_awaited_once()
        self.window.return_value = OTHER
        await self.p.tick()
        self.p.host.stop_speaking.assert_awaited_once()
        self.assertIsNone(self.p.job)

    async def test_voice(self):
        await self.p.tick()
        self.p.rhythm.last = asyncio.get_running_loop().time()
        await self.p.react(GAME, 90)
        self.p.host.speak.assert_awaited_once_with("Вот это прыжок!")
        self.assertEqual(self.p.last_result, "Озвучено")
        self.assertGreater(self.p.due, self.p.rhythm.last + 89)

    async def test_manual(self):
        self.p.config = {"mode": "Вручную", "voice": False}
        await self.p.tick()
        self.assertIsNone(self.p.job)
        self.assertTrue((await self.p.game_comment_now())["ok"])
        self.assertFalse((await self.p.game_comment_now())["ok"])
        await self.p.job
        stats = await self.p.commentary_status()
        self.assertEqual(stats["комментариев_с_запуска"], 1)
        self.assertEqual(stats["последняя_реплика"], "Вот это прыжок!")
        self.assertEqual(stats["последняя_игра"], "Terraria")
        self.assertIsNone(stats["до_следующей_возможности_сек"])
        self.p.host.speak.assert_not_called()

    async def test_manual_requires_game(self):
        self.window.return_value = OTHER
        self.assertFalse((await self.p.game_comment_now())["ok"])
        self.window.return_value = GAME
        await self.p.set_commentary(False)
        self.assertFalse((await self.p.game_comment_now())["ok"])
        self.p.host.send_chat_message.assert_not_called()

    async def test_timer_counts_only_foreground_per_window(self):
        self.p.config = {"mode": "По таймеру", "interval": 30}
        factorio = (3, 5, r"G:\SteamLibrary\steamapps\common\Factorio\bin\x64\factorio.exe")
        with patch("main.time") as clock:
            async def run_ticks(window, start, duration):
                self.window.return_value = window
                for i in range(duration * 2 + 1):
                    clock.monotonic.return_value = start + i / 2
                    await self.p.tick()
            await run_ticks(GAME, 0, 20)
            await run_ticks(OTHER, 21, 100)
            await run_ticks(factorio, 122, 11)
            self.assertEqual(self.p.timers[factorio], 11)
            await run_ticks(GAME, 134, 9)
            self.assertEqual((await self.p.commentary_status())["до_следующей_возможности_сек"], 1)
            self.assertIsNone(self.p.job)
            clock.monotonic.return_value = 144
            await self.p.tick()
            await self.p.job
            self.p.host.speak.assert_awaited_once()
            self.assertEqual(self.p.timers[GAME], 0)

    async def test_custom_game(self):
        self.p.config = {"games": r"D:\Games\Demo.exe"}
        self.window.return_value = (33, 99, r"D:\Games\Demo.exe")
        self.p.host.send_chat_message.side_effect = None
        async def answer():
            yield plugin_pb2.PluginChatChunk(text="GAME: Вот это поворот!")
            yield plugin_pb2.PluginChatChunk(done=True)
        self.p.host.send_chat_message.return_value = answer()
        await self.p.game_comment_now()
        await self.p.job
        prompt = self.p.host.send_chat_message.call_args.args[0]
        self.assertIn("Demo", prompt)
        self.assertNotIn("Factorio", prompt)
        self.assertEqual(self.p.count, 1)
        self.p.host.speak.assert_awaited_once()

    async def test_skipped_attempt_not_counted(self):
        self.answer = "SKIP"
        await self.p.game_comment_now()
        await self.p.job
        self.assertEqual(self.p.count, 0)
        self.assertFalse(self.p.history)

    async def test_input_during_reply(self):
        await self.p.tick()
        self.p.job = asyncio.create_task(asyncio.sleep(60))
        try:
            with patch("main.input_stamp", return_value=777):
                await self.p.tick()
            self.assertIsNotNone(self.p.rhythm.last)
            self.p.host.send_chat_message.assert_not_called()
        finally:
            await self.p.reset()

    async def test_config_compatibility(self):
        await self.p.on_config_changed({"enabled": "false", "voice": "0", "mode": "unknown"})
        self.assertIsNone(self.p.current())
        self.assertFalse(self.p.config["voice"])
        self.assertEqual(self.p.mode, "Вручную")
        await self.p.on_config_changed({"exclude": None})
        self.assertIsNone(self.p.current())

    async def test_voice_timeout(self):
        self.p.host.speak.side_effect = asyncio.TimeoutError()
        await self.p.game_comment_now()
        await self.p.job
        self.p.host.stop_speaking.assert_awaited_once()
        self.assertFalse(self.p.speaking)
        self.assertFalse(self.p.busy)

