"""Validated settings. Monitoring and mute always reset on launch."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile


def config_path():
    local_data = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return local_data / "MicrophoneApp" / "settings.json"


@dataclass(frozen=True)
class Settings:
    microphone: str = ""
    speaker: str = ""
    input_gain: int = 100
    output_level: int = 15

    @classmethod
    def load(cls, path):
        defaults = cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return defaults
        if not isinstance(data, dict):
            raise ValueError("Settings must be a JSON object.")

        validated = {}
        for field, default in asdict(defaults).items():
            value = data.get(field)
            if type(value) is str and type(default) is str and len(value) <= 1024:
                validated[field] = value
            if type(value) is int and type(default) is int:
                maximum = 200 if field == "input_gain" else 100
                if 0 <= value <= maximum:
                    validated[field] = value
        return cls(**validated)

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as temporary:
            pending = Path(temporary.name)
            try:
                json.dump(asdict(self), temporary, indent=2)
                temporary.close()
                pending.replace(path)
            finally:
                temporary.close()
                pending.unlink(missing_ok=True)
