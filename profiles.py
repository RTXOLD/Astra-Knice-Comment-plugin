"""Local preferences for recognized games. Profiles never authorize a process."""
import json
import os
from pathlib import Path
import tempfile


STYLES = {
    "Напарница": "Говори как подруга рядом. Иногда шути, подмечай удачные ходы.",
    "Тактик": "Предложи один конкретный следующий ход по видимой ситуации. Не делай предположений о скрытых механиках.",
    "Болельщица": "Эмоционально поддержи игрока, отметь конкретную деталь. Без советов.",
    "Ирония": "Мягко пошути над игровой ситуацией, без насмешек над игроком и без советов.",
    "Спокойно": "Спокойно отметь одну интересную деталь, до восьми слов. Без советов и восклицаний.",
}


class Profiles:
    def __init__(self, path=None):
        self.path = path or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "GameCommentator" / "profiles.json"
        self.entries = {}
        self.error = ""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError
            for name, prefs in data.items():
                if not isinstance(prefs, dict) or set(prefs) - {"style", "interval"}:
                    raise ValueError
                if "style" in prefs and prefs["style"] not in STYLES:
                    raise ValueError
                seconds = prefs.get("interval", 90)
                if type(seconds) is not int or not 30 <= seconds <= 7200:
                    raise ValueError
            self.entries = data
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            self.error = "Не удалось прочитать profiles.json. Используются общие настройки."

    def save(self, name, prefs):
        if self.error:
            raise ValueError(self.error)
        updated = self.entries.copy()
        if prefs:
            updated[name] = prefs
        else:
            updated.pop(name, None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            tmp = Path(f.name)
        try:
            tmp.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
            self.entries = updated
        finally:
            tmp.unlink(missing_ok=True)
