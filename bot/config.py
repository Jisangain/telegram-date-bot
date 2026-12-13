"""Settings, read from .env (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
MIN_AGE = 18  # not configurable on purpose


@dataclass(frozen=True)
class Config:
    tokens: tuple[str, ...]
    admin_ids: frozenset[int] = frozenset()
    data_dir: Path = BASE_DIR / "data"
    blur_unlock: int = 10      # messages each before the blur gets lighter
    reveal_unlock: int = 20    # messages each before photo, name and media unlock
    blur_strong: float = 3.0   # blur radius as % of the photo's longest side
    blur_light: float = 1.4
    queue_hours: float = 12    # searches older than this are dropped
    rematch_minutes: int = 120  # the same two people aren't paired again this soon
    active_step_minutes: int = 5   # matching order: people active in the last 0-5 min first, then 5-10 ...
    active_minutes: int = 20       # ... up to this; after it, just whoever searched first
    gap_first: float = 8       # seconds between counted messages, for the first BLUR_UNLOCK
    gap_second: float = 4      # ... and until REVEAL_UNLOCK; after that no gap


def _ids(value: str) -> frozenset[int]:
    return frozenset(int(x) for x in value.replace(" ", "").split(",") if x)


def load(env_file: Path | None = BASE_DIR / ".env") -> Config:
    if env_file is not None:
        load_dotenv(env_file)
    env = os.environ.get
    tokens = tuple(t.strip() for t in env("BOT_TOKENS", "").split(",") if t.strip())
    if not tokens:
        raise SystemExit("BOT_TOKENS is empty: put your bot tokens in .env (see .env.example).")
    data_dir = Path(env("DATA_DIR") or BASE_DIR / "data")
    if not data_dir.is_absolute():
        data_dir = BASE_DIR / data_dir
    cfg = Config(
        tokens=tokens,
        admin_ids=_ids(env("ADMIN_IDS", "")),
        data_dir=data_dir,
        blur_unlock=int(env("BLUR_UNLOCK", 10)),
        reveal_unlock=int(env("REVEAL_UNLOCK", 20)),
        blur_strong=float(env("BLUR_STRONG", 3.0)),
        blur_light=float(env("BLUR_LIGHT", 1.4)),
        queue_hours=float(env("QUEUE_HOURS", 12)),
        rematch_minutes=int(env("REMATCH_MINUTES", 120)),
        active_step_minutes=int(env("MATCH_ACTIVE_STEP_MINUTES", 5)),
        active_minutes=int(env("MATCH_ACTIVE_MINUTES", 20)),
        gap_first=float(env("COUNT_GAP_FIRST", 8)),
        gap_second=float(env("COUNT_GAP_SECOND", 4)),
    )
    if not 0 < cfg.active_step_minutes <= cfg.active_minutes:
        raise SystemExit("Need 0 < MATCH_ACTIVE_STEP_MINUTES <= MATCH_ACTIVE_MINUTES.")
    if not 0 < cfg.blur_unlock <= cfg.reveal_unlock:
        raise SystemExit("Need 0 < BLUR_UNLOCK <= REVEAL_UNLOCK.")
    return cfg
