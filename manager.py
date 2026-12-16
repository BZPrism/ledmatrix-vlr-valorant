"""Valorant esports (VLR.gg) plugin for LEDMatrix.

Pulls live / recent / upcoming matches from a vlrggapi instance and rotates
through one match card at a time, like the sports scoreboard plugins.
"""

import time
from datetime import datetime, timezone

import requests
from PIL import Image, ImageDraw, ImageFont

from src.plugin_system.base_plugin import BasePlugin

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

WHITE = (255, 255, 255)
GRAY = (150, 150, 150)
RED = (255, 70, 85)       # Valorant red, used for LIVE and winners' accent
GREEN = (80, 220, 120)
YELLOW = (255, 210, 60)


class VlrValorantPlugin(BasePlugin):
    def __init__(self, plugin_id, config, display_manager, cache_manager, plugin_manager):
        super().__init__(plugin_id, config, display_manager, cache_manager, plugin_manager)

        self.api_base = config.get("api_base_url", "https://vlrggapi.vercel.app").rstrip("/")
        self.favorites = [t.lower() for t in config.get("favorite_teams", []) if t]
        self.favorites_only = config.get("favorites_only", False)
        self.event_filters = [e.lower() for e in config.get("event_filters", []) if e]
        self.show = {
            "live": config.get("show_live", True),
            "recent": config.get("show_recent", True),
            "upcoming": config.get("show_upcoming", True),
        }
        self.max_per_type = int(config.get("max_matches_per_type", 5))
        self.seconds_per_match = float(config.get("seconds_per_match", 6))
        self.live_interval = int(config.get("live_update_interval", 60))
        self.schedule_interval = int(config.get("schedule_update_interval", 600))

        tz_name = config.get("timezone", "America/New_York")
        try:
            self.tz = ZoneInfo(tz_name) if ZoneInfo else timezone.utc
        except Exception:
            self.tz = timezone.utc

        # Raw data per list, plus last-fetch timestamps for throttling.
        self.data = {"live": [], "recent": [], "upcoming": []}
        self._last_fetch = {"live": 0.0, "recent": 0.0, "upcoming": 0.0}
        self._cards = []          # flattened, filtered list of (kind, match)
        self._rotation_start = time.time()

        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "LEDMatrix-vlr-valorant/0.1"})

        self.logger.info("Valorant plugin initialised (API: %s)", self.api_base)

    # ------------------------------------------------------------------ data

    # vlrggapi uses q=live_score | results | upcoming on /match
    _QUERY = {"live": "live_score", "recent": "results", "upcoming": "upcoming"}

    def _fetch(self, kind):
        url = f"{self.api_base}/match"
        resp = self.session.get(url, params={"q": self._QUERY[kind]}, timeout=10)
        resp.raise_for_status()
        payload = resp.json()
        segments = payload.get("data", {}).get("segments", [])
        return segments if isinstance(segments, list) else []

    def update(self):
        now = time.time()
        changed = False
        for kind in ("live", "recent", "upcoming"):
            if not self.show[kind]:
                continue
            interval = self.live_interval if kind == "live" else self.schedule_interval
            if now - self._last_fetch[kind] < interval:
                continue
            self._last_fetch[kind] = now  # set first so failures don't cause hammering
            try:
                self.data[kind] = self._fetch(kind)
                changed = True
            except Exception as exc:
                # Keep showing the previous data if the API hiccups.
                self.logger.warning("VLR %s fetch failed: %s", kind, exc)
        if changed or not self._cards:
            self._rebuild_cards()

    # --------------------------------------------------------------- filters

    @staticmethod
    def _g(match, *keys, default=""):
        """Return the first non-empty value among several possible key names."""
        for k in keys:
            v = match.get(k)
            if v not in (None, ""):
                return v
        return default

    def _is_favorite(self, match):
        names = (str(self._g(match, "team1")).lower(), str(self._g(match, "team2")).lower())
        return any(f in n for f in self.favorites for n in names)

    def _event_name(self, match):
        return str(self._g(match, "match_event", "tournament_name", "event", default=""))

    def _passes(self, match):
        if self.favorites_only and not self._is_favorite(match):
            return False
        if self.event_filters:
            hay = (self._event_name(match) + " " + str(self._g(match, "match_series", "round_info"))).lower()
            if not any(f in hay for f in self.event_filters):
                return False
        return True

    def _rebuild_cards(self):
        cards = []
        for kind in ("live", "recent", "upcoming"):
            if not self.show[kind]:
                continue
            matches = [m for m in self.data[kind] if self._passes(m)]
            # Favorites first, then API order.
            matches.sort(key=lambda m: 0 if self._is_favorite(m) else 1)
            cards.extend((kind, m) for m in matches[: self.max_per_type])
        self._cards = cards

    # --------------------------------------------------------------- display

    def _fonts(self):
        font = getattr(self.display_manager, "small_font", None)
        if not isinstance(font, ImageFont.ImageFont) and not hasattr(font, "getbbox"):
            font = ImageFont.load_default()
        return font

    def _size(self):
        m = getattr(self.display_manager, "matrix", None)
        w = getattr(m, "width", None) or getattr(self.display_manager, "width", 128)
        h = getattr(m, "height", None) or getattr(self.display_manager, "height", 32)
        return int(w), int(h)

    @staticmethod
    def _fit(draw, text, font, max_w):
        """Truncate text so it fits in max_w pixels."""
        text = str(text)
        while text and draw.textlength(text, font=font) > max_w:
            text = text[:-1]
        return text

    def _upcoming_label(self, match):
        raw = self._g(match, "unix_timestamp", "match_time", default="")
        eta = self._g(match, "time_until_match", "eta", default="")
        try:
            dt = datetime.strptime(str(raw), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            return dt.astimezone(self.tz).strftime("%a %-I:%M%p")
        except Exception:
            return str(eta) or "TBD"

    def _render_card(self, kind, match):
        w, h = self._size()
        img = Image.new("RGB", (w, h), (0, 0, 0))
        d = ImageDraw.Draw(img)
        font = self._fonts()

        t1 = str(self._g(match, "team1", default="TBD"))
        t2 = str(self._g(match, "team2", default="TBD"))
        s1 = self._g(match, "score1", "team1_score", default="")
        s2 = self._g(match, "score2", "team2_score", default="")
        event = self._event_name(match)

        # Header: status
        if kind == "live":
            status, color = "LIVE", RED
            extra = self._g(match, "current_map", "map_number", default="")
            if extra:
                status = f"LIVE  {extra}"
        elif kind == "recent":
            status, color = "FINAL", GRAY
        else:
            status, color = self._upcoming_label(match), YELLOW
        d.text((2, 0), self._fit(d, status, font, w // 2), font=font, fill=color)
        d.text((w // 2 + 4, 0), self._fit(d, event, font, w // 2 - 6), font=font, fill=GRAY)

        # Teams + scores, two rows
        score_w = 18
        name_w = w - score_w - 4
        row_y = [11, 21] if h >= 32 else [h // 3, 2 * h // 3]
        winner = None
        try:
            if kind == "recent" and s1 != "" and s2 != "":
                winner = 1 if int(s1) > int(s2) else 2 if int(s2) > int(s1) else None
        except (TypeError, ValueError):
            pass

        for i, (name, score) in enumerate(((t1, s1), (t2, s2)), start=1):
            fav = any(f in name.lower() for f in self.favorites)
            col = GREEN if winner == i else (YELLOW if fav else WHITE)
            d.text((2, row_y[i - 1]), self._fit(d, name, font, name_w), font=font, fill=col)
            if score != "":
                d.text((w - score_w, row_y[i - 1]), str(score), font=font, fill=col)
        return img

    def _render_message(self, text):
        w, h = self._size()
        img = Image.new("RGB", (w, h), (0, 0, 0))
        d = ImageDraw.Draw(img)
        font = self._fonts()
        d.text((2, h // 2 - 4), self._fit(d, text, font, w - 4), font=font, fill=GRAY)
        return img

    def display(self, force_clear=False):
        if not self._cards:
            img = self._render_message("VALORANT: no matches")
        else:
            elapsed = time.time() - self._rotation_start
            idx = int(elapsed // self.seconds_per_match) % len(self._cards)
            kind, match = self._cards[idx]
            img = self._render_card(kind, match)

        if force_clear:
            self.display_manager.clear()
        self.display_manager.image.paste(img)
        self.display_manager.update_display()
