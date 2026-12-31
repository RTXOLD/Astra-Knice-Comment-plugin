from pathlib import Path, PureWindowsPath
import struct
import tempfile
import unittest
from unittest.mock import patch

from detection import identify, records


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.exe = self.root / "Unknown.exe"
        self.exe.touch()

    def unity(self, exe):
        (exe.parent / "UnityPlayer.dll").touch()
        data = exe.with_name(exe.stem + "_Data")
        data.mkdir()
        (data / "globalgamemanagers").touch()

    def test_unity_and_controls(self):
        self.assertFalse(identify(str(self.exe), {}))
        other = self.root / "New.exe"
        other.touch()
        self.unity(other)
        self.assertEqual(identify(str(other), {}), "Unity")
        self.assertFalse(identify(str(other), {"engines": False}))
        self.assertFalse(identify(str(other), {"auto_detect": False}))
        self.assertFalse(identify(str(other), {"exclude": "NEW.EXE"}))

    def test_unreal(self):
        base = self.root / "Adventure"
        (base / "Content/Paks").mkdir(parents=True)
        exe = base / "Binaries/Win64/Adventure-Win64-Shipping.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        self.assertEqual(identify(str(exe), {}), "Unreal Engine")

    def test_godot(self):
        self.exe.with_suffix(".pck").write_bytes(b"GDPC")
        self.assertEqual(identify(str(self.exe), {}), "Godot")

    def test_exclude_overrides_lists(self):
        game = r"D:\SteamLibrary\steamapps\common\Terraria\Terraria.exe"
        for value in (game, "helper.exe;terraria.exe"):
            self.assertFalse(identify(game, {"exclude": value, "games": game}))

    def test_helper(self):
        launcher = self.root / "start_protected_game.exe"
        launcher.touch()
        self.unity(launcher)
        self.assertFalse(identify(str(launcher), {}))

    def test_steam_types_and_exact_path(self):
        steam = self.root / "steamapps"
        game = steam / "common/NewTitle/Unknown.exe"
        game.parent.mkdir(parents=True)
        game.touch()
        (steam / "appmanifest_123.acf").write_text('"installdir" "NewTitle"')
        self.unity(game)
        paths = {PureWindowsPath("Unknown.exe")}
        with patch("detection.steam_catalog", return_value={123: ("application", paths)}):
            self.assertFalse(identify(str(game), {}))
        with patch("detection.steam_catalog", return_value={123: ("game", paths)}):
            self.assertEqual(identify(str(game), {"engines": False}), "Steam")
            tool = game.with_name("Other.exe")
            tool.touch()
            self.assertFalse(identify(str(tool), {}))

    def test_steam_binary_and_corruption(self):
        keys = b"common\0type\0executable\0"
        body = bytes(20) + struct.pack("<BI", 0, 0) + struct.pack("<BI", 1, 1) + b"Game\0"
        body += struct.pack("<BI", 1, 2) + b"bin/New.exe\0"
        header = b"*DV\x07" + bytes(12) + struct.pack("<4I", 1, 80, 3, len(keys)) + bytes(12)
        data = header + struct.pack("<3I", 42, 0, len(body)) + bytes(68) + keys + body
        self.assertEqual(dict(records(data))[42], ("game", {PureWindowsPath("bin/New.exe")}))
        for invalid in (b"", data[:-1], data[:60], bytes(500)):
            self.assertFalse(list(records(invalid)))

