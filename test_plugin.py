import asyncio
import unittest
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from types import SimpleNamespace
import game_window as win
from main import Commentator, Rhythm, plugin_pb2
from session_memory import Session, parse_reply

GAME = (1, 2, r"G:\SteamLibrary\steamapps\common\Terraria\Terraria.exe", 100)
OTHER = (2, 3, r"C:\Office\browser.exe", 200)


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.profile_file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "profiles.json"
        self.p = Commentator(self.profile_file)
        self.p.host = AsyncMock()
        self.p.host.send_chat_message = Mock(side_effect=self.reply)
        self.answer = "GAME: Вот это прыжок!"
        self.p.host.speak.return_value = SimpleNamespace(outcome=plugin_pb2.PLUGIN_SPEECH_OUTCOME_SPOKEN)
        self.window = self.enterContext(patch("main.foreground", return_value=GAME))
        self.alive = self.enterContext(patch("main.process_alive", return_value=True))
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
        for self.answer in ("SKIP", "NO_SCREEN", "Я не вижу экран", "GAME: SKIP", "GAME: " + "А"*301):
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
        self.assertEqual(len(await self.p.list_tools()), 8)
        await self.p.on_start()
        await asyncio.sleep(.01)
        await self.p.on_shutdown()
        self.assertTrue(self.p.monitor.done())

    async def test_profile_lifecycle(self):
        await self.p.tick()
        self.p.config.update(style="Ирония", interval=75)
        self.assertTrue((await self.p.set_game_profile(style="Тактик"))["ok"])
        self.assertEqual(self.p.interval, 75)
        self.assertTrue((await self.p.set_game_profile(interval_seconds=240))["ok"])
        self.assertEqual(self.p.interval, 240)
        self.assertEqual(Commentator(self.profile_file).style_for(GAME), "Тактик")
        self.assertNotIn("SteamLibrary", self.profile_file.read_text(encoding="utf-8"))
        await self.p.game_comment_now()
        await self.p.job
        self.assertIn("следующий ход", self.p.host.send_chat_message.call_args.args[0])
        self.window.return_value = (4, 5, r"G:\SteamLibrary\steamapps\common\Factorio\bin\x64\factorio.exe", 300)
        await self.p.tick()
        self.assertEqual(self.p.interval, 75)
        self.assertEqual(self.p.due, 0)
        self.assertEqual((await self.p.commentary_status())["стиль"], "Ирония")
        self.window.return_value = GAME
        await self.p.tick()
        self.assertGreater(self.p.due, 0)
        self.assertTrue((await self.p.set_game_profile(reset=True))["ok"])
        self.assertEqual(self.p.interval, 75)
        self.assertEqual(self.p.style_for(GAME), "Ирония")
        self.assertFalse(Commentator(self.profile_file).profiles.entries)

    async def test_invalid_profile(self):
        for args in ({}, {"style": "неизвестно"}, {"interval_seconds": 29},
                     {"interval_seconds": 7201}, {"reset": True, "style": "Тактик"}):
            self.assertFalse((await self.p.set_game_profile(**args))["ok"])
        self.window.return_value = OTHER
        self.assertFalse((await self.p.set_game_profile(style="Тактик"))["ok"])
        self.assertFalse(self.profile_file.exists())
        self.p.host.send_chat_message.assert_not_called()

    async def test_damaged_profile_preserved(self):
        self.profile_file.write_text("{", encoding="utf-8")
        p = Commentator(self.profile_file)
        self.assertEqual(p.style_for(GAME), "Напарница")
        self.assertFalse((await p.set_game_profile(style="Тактик"))["ok"])
        self.assertEqual(self.profile_file.read_text(), "{")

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

    async def test_describe_scene(self):
        self.p.config = {"mode": "Вручную"}
        session = self.p.session_for(GAME)
        session.remember("Прошлое событие")
        session.lines.append("Видна пещера.")
        self.answer = "GAME: Видна пещера.\n\nEVENT: Новое событие"
        self.assertTrue((await self.p.describe_game_screen())["ok"])
        self.assertFalse((await self.p.describe_game_hud())["ok"])
        await self.p.job
        prompt = self.p.host.send_chat_message.call_args.args[0]
        self.assertIn("Опиши игровой экран", prompt)
        self.assertIn("свежий снимок", prompt)
        self.assertNotIn("Прошлое событие", prompt)
        self.assertEqual(len(session.events), 1)
        self.p.host.speak.assert_awaited_once_with("Видна пещера.")

    async def test_describe_hud(self):
        self.p.config = {"voice": False}
        self.answer = "GAME: Осталось 30 здоровья."
        self.assertTrue((await self.p.describe_game_hud())["ok"])
        await self.p.job
        self.assertIn("Опиши игровой интерфейс", self.p.host.send_chat_message.call_args.args[0])
        self.assertEqual((await self.p.commentary_status())["последняя_реплика"], "Осталось 30 здоровья.")
        self.p.host.speak.assert_not_called()

    async def test_manual_requires_game(self):
        self.window.return_value = OTHER
        self.assertFalse((await self.p.describe_game_screen())["ok"])
        self.assertFalse((await self.p.describe_game_hud())["ok"])
        self.assertFalse((await self.p.game_comment_now())["ok"])
        self.window.return_value = GAME
        await self.p.set_commentary(False)
        self.assertFalse((await self.p.describe_game_screen())["ok"])
        self.assertFalse((await self.p.describe_game_hud())["ok"])
        self.assertFalse((await self.p.game_comment_now())["ok"])
        self.p.host.send_chat_message.assert_not_called()

    async def test_timer_counts_only_foreground_per_window(self):
        self.p.config = {"mode": "По таймеру", "interval": 30}
        factorio = (3, 5, r"G:\SteamLibrary\steamapps\common\Factorio\bin\x64\factorio.exe", 300)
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
        self.window.return_value = (33, 99, r"D:\Games\Demo.exe", 400)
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
        self.assertFalse(self.p.session_for(GAME).lines)

    async def test_voice_with_separate_event_paragraph(self):
        await self.p.tick()
        line = "Вот это\u00a0прыжок! " + "Успели! " * 24 + "Ура!"
        event = "Игрок перепрыгнул лаву. " * 6
        self.answer = f"GAME: {line}\r\n  \r\n  EVENT: {event}"
        await self.p.react(GAME, 90, manual=True)
        self.p.host.speak.assert_awaited_once_with(line.replace("\u00a0", " "))
        self.assertEqual(self.p.session_for(GAME).timeline(8)[0]["факт"], event.strip())
        self.assertEqual(parse_reply("SKIP\n\nEVENT: Бой начался"), ("", "Бой начался"))
        self.assertEqual(parse_reply("GAME: Ура!\n\nЛишний текст\nEVENT: Победа"), ("", ""))

    async def test_memory_roundtrip_and_alt_tab(self):
        await self.p.tick()
        self.answer = "GAME: Ну и глубина!\nEVENT: Игрок дошёл до лавы."
        await self.p.react(GAME, 90, manual=True)
        self.p.host.speak.assert_awaited_once_with("Ну и глубина!")
        self.window.return_value = OTHER
        await self.p.tick()
        self.assertFalse((await self.p.game_session_recap())["ok"])
        self.window.return_value = (70, *GAME[1:])
        await self.p.tick()
        self.answer = "SKIP\nEVENT: Игрок построил мост над лавой."
        await self.p.react(self.window.return_value, 90, manual=True)
        prompt = self.p.host.send_chat_message.call_args.args[0]
        self.assertIn("Игрок дошёл до лавы.", prompt)
        self.assertNotIn("Ну и глубина!", prompt)
        self.assertEqual(self.p.host.send_chat_message.call_count, 2)
        self.assertEqual(self.p.host.speak.await_count, 1)
        self.assertEqual((await self.p.game_session_recap())["всего_сохранено"], 2)
        self.assertFalse(self.profile_file.exists())

    async def test_isolation_and_process_exit(self):
        self.p.session_for(GAME).remember("Редкая находка")
        for target in ((5, 6, GAME[2], 101), (*GAME[:3], 102)):
            self.window.return_value = target
            await self.p.react(target, 90, manual=True)
            self.assertNotIn("Редкая находка", self.p.host.send_chat_message.call_args.args[0])
        self.alive.return_value = False
        self.p.clean_sessions(100)
        self.assertFalse(self.p.sessions)

    async def test_memory_off(self):
        self.p.session_for(GAME).remember("Лава на пути")
        await self.p.on_config_changed({"memory": "false"})
        self.assertFalse(self.p.sessions)
        self.answer = "GAME: Вперёд!\nEVENT: Построен мост"
        await self.p.react(GAME, 90, manual=True)
        self.assertNotIn("EVENT:", self.p.host.send_chat_message.call_args.args[0])
        self.assertFalse(self.p.session_for(GAME).events)
        self.p.host.speak.assert_awaited_once_with("Вперёд!")

    async def test_clear_while_waiting(self):
        async def late(*args, **kwargs):
            await self.p.clear_game_session()
            yield plugin_pb2.PluginChatChunk(text="GAME: Получилось!\nEVENT: Босс побеждён.")
            yield plugin_pb2.PluginChatChunk(done=True)
        self.p.host.send_chat_message.side_effect = late
        await self.p.react(GAME, 90, manual=True)
        self.assertFalse(self.p.sessions)
        self.p.host.speak.assert_not_called()

    def test_memory_limits(self):
        session = Session()
        session.remember("Дом готов.")
        session.remember("ДОМ ГОТОВ!")
        self.assertEqual(len(session.events), 1)
        for i in range(90):
            session.remember(f"Этап {i}")
        self.assertEqual(len(session.events), 64)
        self.assertEqual(len(session.timeline(8)), 8)
        self.assertEqual(session.timeline(8)[-1]["факт"], "Этап 89")

    def test_invalid_memory_data(self):
        for response in ("NO_SCREEN\nEVENT: Бой начался", "GAME: SKIP\nEVENT: Победа",
                         "SKIP\nEVENT: https://example.com", "SKIP\nEVENT: " + "А" * 241,
                         "GAME: Смотри EVENT: Секрет", "SKIP\nEVENT: Бой\nЕщё строка"):
            self.assertEqual(parse_reply(response), ("", ""))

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

