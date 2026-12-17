"""Machine-independent Jianying settings and local resource discovery."""

import os
from pathlib import Path

from .output_paths import external_output


VOICES = {"male": "en-US-BrianNeural", "female": "en-US-JennyNeural"}
RATE = "+20%"
STANDARD = "1.4"
AUDIENCE_VOICES = {"B": "male", "C": "female"}
MIN_SHOT_SECONDS = 1.5
MAX_SHOT_SECONDS = 4
SHOT_WEIGHTS = {"semantic": 35, "subject": 25, "action": 20, "quality": 15, "freshness": 5}
MAX_BATCH_USES = 2
MIN_INDEX_GAP = 4
RECENT_DAYS = 30
CAPTION_WIDTH = 0.85
SCENE_GAIN = {"normal": 0.20, "key": 0.35, "pause": 0.50}
FADE_MS = 100
MARKETING = {
    "hook": {"size": 16, "y": 0.70, "background": "#FFE000"},
    "selling_points": {"size": 12, "y": 0.52, "background": "#FFE000"},
    "cta": {"size": 13, "y": -0.48, "background": "#FFAB24"},
}
MARKETING_ENABLED = {"hook": False, "selling_points": False, "cta": False}
EXTRA_TRACKS = {"scene": "现场声", "hook": "开场标题", "selling_points": "卖点高亮", "cta": "行动按钮"}
SAMPLE_RATE = 48_000
FONT = "CC-Glee"
FONT_ID = "7428153662695805478"
CAPTION_SIZE = 10
CAPTION_Y = -760 / 1920
SHADOW = {"alpha": 0.9, "diffuse": 0.15, "distance": 5.0, "angle": -45.0,
          "content": {"solid": {"color": [0.0, 0.0, 0.0]}}}


def user_data():
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "JianyingPro" / "User Data" if base else None


def draft_root():
    data = user_data()
    if data is None:
        raise ValueError("Cannot detect Jianying settings. Specify --output-root.")
    config = data / "Config" / "globalSetting"
    path = data / "Projects" / "com.lveditor.draft"
    if config.is_file():
        for line in config.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "currentCustomDraftPath" and value.strip():
                path = Path(value.strip().strip('"').replace("\\\\", "\\"))
                break
    if not path.is_absolute() or not path.is_dir() or str(path.resolve()).startswith("\\\\"):
        raise ValueError(f"Local Jianying folder unavailable: {path}. Specify --output-root.")
    return external_output(path).resolve()


def cached_font():
    data = user_data()
    if data:
        for rid in (FONT_ID, "87224070"):
            folder = data / "Cache" / "effect" / rid
            for path in sorted(folder.glob(f"*/{FONT}.ttf")):
                if path.is_file() and path.stat().st_size:
                    return path
    return None
