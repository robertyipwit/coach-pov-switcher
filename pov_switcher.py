"""
Coach POV Switcher — full-screen viewer for the five player NDI feeds.

Keys
  Left / Right  (or PageUp / PageDown, mouse wheel)   previous / next player
  1-5           jump to a player
  Space         all feeds live (instant switching) / eco (only the feed on screen)
  Backspace     back to the previous view
  H             keep the player bar on screen / auto-hide it
  S             show NDI sources found on the network
  F / F11       full screen on / off
  Esc / Q       quit

Eco mode (default): only the feed on screen is received; the others are disconnected,
which keeps internet and CPU/GPU load low, and a switch takes a second or two.
All live (Space): all five feeds stay connected and decoded in the background,
so a switch shows the new player on the very next frame.

Run:  python pov_switcher.py            (uses config.json next to this file)
      python pov_switcher.py --demo     (fake feeds, to try the keys without NDI)
"""
from __future__ import annotations

import argparse
import json
import math
import re
import os
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame
from pygame._sdl2.video import Renderer, Texture, Window

# Folder the app lives in: next to the .exe when packaged, else next to this file.
HERE = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent)

DEFAULT_CONFIG = {
    "players": [
        {"name": "Trent", "source": "NE-22012026135"},
        {"name": "Nate", "source": "NE-22012026139"},
        {"name": "Eduardo", "source": "SATO-COMPUTAH"},
        {"name": "Francisco", "source": "CAPS"},
        {"name": "Hyun-min", "source": "DESKTOP-CKSFGSB"},
    ],
    "extra_ips": "",
    "keep_all_warm": False,
    "start_fullscreen": True,
    "always_show_name": True,
    "hud_seconds": 1.5,
}


class FatalError(Exception):
    """A problem the coach needs to read; shown in a pop-up, not a console."""

# HUD colours (Jarvis-style cyan on near-black)
CYAN = (0, 229, 255)
CYAN_DIM = (0, 120, 140)
AMBER = (255, 176, 32)
RED = (255, 70, 85)
WHITE = (235, 245, 250)
GREY = (110, 125, 135)
BG = (4, 10, 16)

STATUS_COLORS = {"live": CYAN, "connecting": AMBER, "lost": RED, "searching": RED, "standby": GREY}
STALE_AFTER = 2.0  # seconds without a frame before we call the signal lost


# --------------------------------------------------------------------------- feeds
class Feed(threading.Thread):
    """One player's video. Holds the most recent frame as BGRA bytes."""

    def __init__(self, idx: int, name: str, source: str):
        super().__init__(daemon=True, name=f"feed-{name}")
        self.idx, self.name, self.source = idx, name, source
        self.active = False           # is this the feed on screen?
        self.warm = True              # keep decoding while off screen
        self.matched_name: str | None = None   # full NDI name we connected to
        self.lock = threading.Lock()
        self.frame: tuple[bytes, int, int] | None = None
        self.seq = 0                  # bumps on every new frame copied
        self.last_frame_at = 0.0      # time of last video frame (any, copied or not)
        self.fps = 0.0
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def status(self) -> str:
        if not self.matched_name:
            return "searching"
        if not (self.active or self.warm):
            return "standby"
        if time.monotonic() - self.last_frame_at > STALE_AFTER:
            return "connecting" if self.last_frame_at == 0 else "lost"
        return "live"

    def _publish(self, buf: bytes, w: int, h: int):
        with self.lock:
            self.frame = (buf, w, h)
            self.seq += 1

    def _tick(self):
        now = time.monotonic()
        if self.last_frame_at:
            dt = now - self.last_frame_at
            if dt > 0:
                self.fps = self.fps * 0.9 + (1.0 / dt) * 0.1
        self.last_frame_at = now


class NdiFeed(Feed):
    def __init__(self, idx, name, source, ndi):
        super().__init__(idx, name, source)
        self.ndi = ndi
        self.pending_source = None    # copy of the NDI Source handed over by the finder
        self.source_obj = None        # the source we connect to when needed
        self.connected = False
        self.recv = None

    def assign(self, src):
        """Called by the finder when a matching source appears or changes."""
        if src.ndi_name != self.matched_name:
            copy = self.ndi.Source()  # own copy: the finder's list is freed on its next scan
            copy.ndi_name, copy.url_address = src.ndi_name, src.url_address
            self.pending_source = copy

    def _make_receiver(self):
        ndi = self.ndi
        rc = ndi.RecvCreateV3()
        rc.color_format = ndi.RECV_COLOR_FORMAT_BGRX_BGRA
        rc.bandwidth = ndi.RECV_BANDWIDTH_HIGHEST
        rc.allow_video_fields = False
        rc.ndi_recv_name = f"Coach POV Switcher - {self.name}"
        return ndi.recv_create_v3(rc)

    def run(self):
        ndi = self.ndi
        self.recv = self._make_receiver()
        while not self._stop.is_set():
            if self.pending_source is not None:
                self.source_obj, self.pending_source = self.pending_source, None
                self.matched_name = self.source_obj.ndi_name
                self.connected = False          # (re)connect below to the new source
            if self.source_obj is None:
                time.sleep(0.1)
                continue

            wanted = self.active or self.warm
            if not wanted:
                if self.connected:              # eco mode: drop the stream entirely
                    ndi.recv_connect(self.recv, None)
                    self.connected = False
                    self.last_frame_at = 0.0
                time.sleep(0.03)
                continue
            if not self.connected:
                ndi.recv_connect(self.recv, self.source_obj)
                self.connected = True
                self.last_frame_at = 0.0

            t, v, a, m = ndi.recv_capture_v2(self.recv, 50)
            if t == ndi.FRAME_TYPE_VIDEO:
                try:
                    self._tick()
                    if self.active:
                        self._publish(*self._to_bytes(v))
                finally:
                    ndi.recv_free_video_v2(self.recv, v)
            elif t == ndi.FRAME_TYPE_AUDIO:
                ndi.recv_free_audio_v2(self.recv, a)
            elif t == ndi.FRAME_TYPE_METADATA:
                ndi.recv_free_metadata(self.recv, m)
        ndi.recv_destroy(self.recv)

    @staticmethod
    def _to_bytes(v):
        w, h = v.xres, v.yres
        arr = v.data
        # data is (h, stride/4, 4) or flat; cut any row padding so rows are w*4 bytes
        if getattr(arr, "ndim", 1) == 3:
            arr = arr[:, :w, :]
            return arr.tobytes(), w, h
        stride = v.line_stride_in_bytes
        raw = bytes(arr)
        if stride == w * 4:
            return raw[: w * h * 4], w, h
        return b"".join(raw[r * stride: r * stride + w * 4] for r in range(h)), w, h


class DemoFeed(Feed):
    """Synthetic 1080p60 feed so the app can be tried without NDI."""

    COLORS = [(40, 40, 160), (30, 140, 40), (170, 90, 20), (140, 30, 140), (20, 140, 160)]

    def run(self):
        self.matched_name = f"DEMO-{self.name.upper()} (Screen 1)"
        w, h = 1920, 1080
        base = pygame.Surface((w, h))
        r, g, b = self.COLORS[self.idx % 5]
        base.fill((r, g, b))
        font = pygame.font.SysFont("consolas,menlo,dejavusansmono", 140, bold=True)
        label = font.render(self.name.upper(), True, (255, 255, 255))
        base.blit(label, label.get_rect(center=(w // 2, h // 3)))
        n = 0
        while not self._stop.is_set():
            time.sleep(1 / 60)
            if not (self.active or self.warm):
                self.last_frame_at = 0.0        # eco: pretend we're disconnected
                continue
            if self.last_frame_at == 0.0:
                time.sleep(0.7)                 # pretend to connect
            self._tick()
            if not self.active:
                continue
            s = base.copy()
            x = int((math.sin(n / 30) * 0.5 + 0.5) * (w - 200))
            s.fill((255, 255, 255), (x, 620, 200, 200))
            n += 1
            self._publish(pygame.image.tobytes(s, "BGRA"), w, h)


# --------------------------------------------------------------------------- finder
def _tokens(name: str) -> list[str]:
    """Split an NDI name into its parts: 'ROBERTPC-Bridge (SATO-COMPUTAH (Screen 1))'
    -> ['robertpc-bridge', 'sato-computah', 'screen', '1']. Windows PC names never
    contain spaces or brackets, so a PC name is always one whole token."""
    return [t for t in re.split(r"[\s()\[\]{}<>|:,]+", name.lower()) if t]


def match_source(want: str, names: list[str]) -> str | None:
    """Pick the NDI source for a config entry.

    `want` may be a full NDI name ("SATO-COMPUTAH (Screen 1)") or just the
    PC name ("SATO-COMPUTAH"). The PC name must appear as a whole word, so
    "CAPS" will not grab "CAPSULE-PC", but it is found wherever NDI Bridge puts
    it (feeds that come through a Bridge get the Bridge's name added).
    Preference: exact name, then a "Screen" stream, then the shortest name
    (the local feed rather than a bridged copy of it).
    """
    want_l = want.strip().lower()
    if not want_l:
        return None
    exact = [n for n in names if n.lower() == want_l]
    if exact:
        return exact[0]
    if "(" in want_l:  # a full name was given: accept it wrapped by a Bridge
        hits = [n for n in names if want_l in n.lower()]
    else:
        hits = [n for n in names if want_l in _tokens(n)]
    if not hits:
        return None
    hits.sort(key=lambda n: (0 if "screen" in n.lower() else 1, len(n), n))
    return hits[0]


class Finder(threading.Thread):
    def __init__(self, ndi, feeds, extra_ips: str):
        super().__init__(daemon=True, name="ndi-finder")
        self.ndi, self.feeds = ndi, feeds
        fc = ndi.FindCreate()
        fc.show_local_sources = True
        if extra_ips:
            fc.extra_ips = extra_ips
        self.find = ndi.find_create_v2(fc)
        self.names: list[str] = []

    def run(self):
        ndi = self.ndi
        while True:
            ndi.find_wait_for_sources(self.find, 1000)
            sources = ndi.find_get_current_sources(self.find)
            by_name = {s.ndi_name: s for s in sources}
            self.names = sorted(by_name)
            for f in self.feeds:
                hit = match_source(f.source, self.names)
                if hit:
                    f.assign(by_name[hit])


# --------------------------------------------------------------------------- app
class App:
    def __init__(self, cfg: dict, demo: bool):
        pygame.init()
        self.cfg = cfg
        players = cfg["players"][:9]
        self.hud_seconds = float(cfg.get("hud_seconds", 1.5))
        self.always_show_name = bool(cfg.get("always_show_name", True))

        if demo:
            self.feeds = [DemoFeed(i, p["name"], p.get("source", "")) for i, p in enumerate(players)]
            self.finder = None
        else:
            try:
                import NDIlib as ndi
            except ImportError:
                raise FatalError("The NDI library is missing from this copy of the app.")
            if not ndi.initialize():
                raise FatalError("NDI could not start on this computer (CPU not supported?).")
            self.feeds = [NdiFeed(i, p["name"], p["source"], ndi) for i, p in enumerate(players)]
            self.finder = Finder(ndi, self.feeds, cfg.get("extra_ips", ""))
        self.warm = bool(cfg.get("keep_all_warm", False))
        for f in self.feeds:
            f.warm = self.warm
        self.toast_at = -10.0

        self.window = Window("Coach POV Switcher", size=(1600, 900), resizable=True)
        self.renderer = Renderer(self.window, vsync=True)
        self.fullscreen = bool(cfg.get("start_fullscreen", True))
        if self.fullscreen:
            self.window.set_fullscreen(desktop=True)
        pygame.mouse.set_visible(not self.fullscreen)

        self.font_big = pygame.font.SysFont("bahnschrift,segoeui,helveticaneue,dejavusans", 44, bold=True)
        self.font_mid = pygame.font.SysFont("bahnschrift,segoeui,helveticaneue,dejavusans", 26, bold=True)
        self.font_small = pygame.font.SysFont("consolas,menlo,dejavusansmono", 18)

        self.current = 0
        self.previous = 0
        self.switched_at = time.monotonic()
        self.pin_hud = False
        self.show_sources = False
        self.video_tex: Texture | None = None
        self.video_size = (0, 0)
        self.shown_seq = -1
        self.video_owner = -1          # which feed the texture currently holds
        self._hud_cache: dict = {}

    # ---------------------------------------------------------------- switching
    def select(self, idx: int):
        idx %= len(self.feeds)
        if idx == self.current:
            self.switched_at = time.monotonic()
            return
        self.previous = self.current
        with self.feeds[idx].lock:         # never show a picture left over from an earlier visit
            self.feeds[idx].frame = None
        self.feeds[idx].active = True      # start copying the new one first
        self.feeds[self.current].active = False
        self.current = idx
        self.shown_seq = -1
        self.switched_at = time.monotonic()

    def toggle_warm(self):
        self.warm = not self.warm
        for f in self.feeds:
            f.warm = self.warm
        self.toast_at = time.monotonic()

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        if self.fullscreen:
            self.window.set_fullscreen(desktop=True)
        else:
            self.window.set_windowed()
        pygame.mouse.set_visible(not self.fullscreen)

    def handle(self, ev) -> bool:
        if ev.type == pygame.QUIT:
            return False
        if ev.type == pygame.MOUSEWHEEL:
            self.select(self.current + (1 if ev.y < 0 else -1))
        if ev.type != pygame.KEYDOWN:
            return True
        k = ev.key
        if k in (pygame.K_ESCAPE, pygame.K_q):
            return False
        if k in (pygame.K_RIGHT, pygame.K_PAGEDOWN, pygame.K_DOWN):
            self.select(self.current + 1)
        elif k in (pygame.K_LEFT, pygame.K_PAGEUP, pygame.K_UP):
            self.select(self.current - 1)
        elif k == pygame.K_SPACE:
            self.toggle_warm()
        elif k == pygame.K_BACKSPACE:
            self.select(self.previous)
        elif pygame.K_1 <= k <= pygame.K_9 and k - pygame.K_1 < len(self.feeds):
            self.select(k - pygame.K_1)
        elif pygame.K_KP1 <= k <= pygame.K_KP9 and k - pygame.K_KP1 < len(self.feeds):
            self.select(k - pygame.K_KP1)
        elif k == pygame.K_h:
            self.pin_hud = not self.pin_hud
        elif k == pygame.K_s:
            self.show_sources = not self.show_sources
        elif k in (pygame.K_f, pygame.K_F11):
            self.toggle_fullscreen()
        return True

    # ---------------------------------------------------------------- drawing
    def _text_tex(self, key, render_fn):
        """Cache HUD textures; only re-render when `key` changes."""
        hit = self._hud_cache.get(render_fn.__name__)
        if hit and hit[0] == key:
            return hit[1]
        surf = render_fn()
        tex = Texture.from_surface(self.renderer, surf)
        self._hud_cache[render_fn.__name__] = (key, tex)
        return tex

    def _update_video(self):
        feed = self.feeds[self.current]
        with feed.lock:
            if feed.frame is None or feed.seq == self.shown_seq:
                return
            buf, w, h = feed.frame
            self.shown_seq = feed.seq
        self.video_owner = self.current
        if (w, h) != self.video_size:
            self.video_tex = Texture(self.renderer, (w, h), streaming=True)
            self.video_size = (w, h)
        surf = pygame.image.frombuffer(buf, (w, h), "BGRA")
        self.video_tex.update(surf)

    def _fit(self, w, h):
        W, H = self.window.size
        s = min(W / w, H / h)
        dw, dh = int(w * s), int(h * s)
        return pygame.Rect((W - dw) // 2, (H - dh) // 2, dw, dh)

    def draw(self):
        r = self.renderer
        feed = self.feeds[self.current]
        status = feed.status()
        self._update_video()

        r.draw_color = (0, 0, 0, 255)
        r.clear()
        have_video = self.video_tex is not None and self.video_owner == self.current
        # Right after a switch the new feed's first frame is usually one frame away:
        # keep the last picture up for that instant instead of flashing "no signal".
        bridging = (not have_video and self.video_tex is not None and status == "live"
                    and time.monotonic() - self.switched_at < 0.5)
        if have_video or bridging:
            self.video_tex.draw(dstrect=self._fit(*self.video_size))
        if not bridging and (status != "live" or not have_video):
            self._draw_no_signal(feed, status, dim=have_video)

        hud_age = time.monotonic() - self.switched_at
        hud_alpha = 255 if self.pin_hud else int(255 * max(0.0, min(1.0, (self.hud_seconds + 0.4 - hud_age) / 0.4)))
        if hud_alpha > 0:
            self._draw_bar(hud_alpha)
        if self.always_show_name or hud_alpha > 0:
            self._draw_tag(feed, status)
        if self.show_sources:
            self._draw_sources()
        if time.monotonic() - self.toast_at < 2.5:
            self._draw_toast()
        r.present()

    def _draw_toast(self):
        def toast():
            if self.warm:
                head, sub, col = "ALL FEEDS LIVE", "instant switching  ·  Space = eco mode", CYAN
            else:
                head, sub, col = "ECO MODE", "only this player is received  ·  switches take ~1 s  ·  Space = all live", AMBER
            a = self.font_big.render(head, True, col)
            b = self.font_small.render(sub, True, WHITE)
            w = max(a.get_width(), b.get_width()) + 64
            s = pygame.Surface((w, 110), pygame.SRCALPHA)
            s.fill((*BG, 225))
            pygame.draw.rect(s, col, s.get_rect(), 2)
            s.blit(a, ((w - a.get_width()) // 2, 14))
            s.blit(b, ((w - b.get_width()) // 2, 74))
            return s

        tex = self._text_tex(self.warm, toast)
        W, H = self.window.size
        tex.draw(dstrect=((W - tex.width) // 2, 90, tex.width, tex.height))

    def _draw_tag(self, feed, status):
        dot = STATUS_COLORS[status]

        def tag():
            label = f"{self.current + 1}  {feed.name.upper()}" + ("" if self.warm else "   ·  ECO")
            t = self.font_mid.render(label, True, WHITE)
            s = pygame.Surface((t.get_width() + 56, 44), pygame.SRCALPHA)
            s.fill((*BG, 170))
            pygame.draw.rect(s, (*CYAN_DIM, 255), s.get_rect(), 1)
            pygame.draw.line(s, CYAN, (0, 0), (0, 43), 3)
            pygame.draw.circle(s, dot, (22, 22), 6)
            s.blit(t, (38, 22 - t.get_height() // 2))
            return s

        tex = self._text_tex((self.current, status, self.warm), tag)
        tex.draw(dstrect=(24, 24, tex.width, tex.height))

    def _draw_bar(self, alpha):
        statuses = tuple(f.status() for f in self.feeds)

        def bar():
            slot_w, slot_h, gap = 230, 74, 10
            n = len(self.feeds)
            s = pygame.Surface((n * slot_w + (n - 1) * gap, slot_h), pygame.SRCALPHA)
            for i, f in enumerate(self.feeds):
                x = i * (slot_w + gap)
                rect = pygame.Rect(x, 0, slot_w, slot_h)
                on = i == self.current
                s.fill((*BG, 225 if on else 180), rect)
                pygame.draw.rect(s, CYAN if on else CYAN_DIM, rect, 2 if on else 1)
                if on:
                    pygame.draw.line(s, CYAN, (x, slot_h - 4), (x + slot_w - 1, slot_h - 4), 4)
                num = self.font_small.render(str(i + 1), True, CYAN if on else CYAN_DIM)
                s.blit(num, (x + 12, 10))
                name = self.font_mid.render(f.name.upper(), True, WHITE if on else (150, 170, 180))
                s.blit(name, (x + 12, 30))
                col = STATUS_COLORS[statuses[i]]
                pygame.draw.circle(s, col, (x + slot_w - 18, 18), 5)
            return s

        tex = self._text_tex((self.current, statuses), bar)
        tex.alpha = alpha
        W, H = self.window.size
        tex.draw(dstrect=((W - tex.width) // 2, H - tex.height - 28, tex.width, tex.height))

    def _draw_no_signal(self, feed, status, dim):
        W, H = self.window.size
        if dim:
            self.renderer.draw_color = (0, 0, 0, 150)
            self.renderer.draw_blend_mode = 1  # SDL_BLENDMODE_BLEND
            self.renderer.fill_rect((0, 0, W, H))
            self.renderer.draw_blend_mode = 0
        else:
            # faint HUD grid
            self.renderer.draw_color = (*BG, 255)
            self.renderer.fill_rect((0, 0, W, H))
            self.renderer.draw_color = (0, 40, 52, 255)
            for x in range(0, W, 80):
                self.renderer.draw_line((x, 0), (x, H))
            for y in range(0, H, 80):
                self.renderer.draw_line((0, y), (W, y))
        head = {"searching": "NO SIGNAL", "connecting": "CONNECTING…", "lost": "SIGNAL LOST",
                "live": "WAITING FOR VIDEO", "standby": "CONNECTING…"}[status]
        detail = (f"Looking for NDI source  “{feed.source}”" if status == "searching"
                  else f"{feed.matched_name}")

        def msg():
            a = self.font_big.render(f"{feed.name.upper()}  ·  {head}", True, AMBER if status != "searching" else RED)
            b = self.font_small.render(detail, True, (150, 170, 180))
            c = self.font_small.render("S = show NDI sources on the network", True, CYAN_DIM)
            s = pygame.Surface((max(a.get_width(), b.get_width(), c.get_width()), 120), pygame.SRCALPHA)
            s.blit(a, ((s.get_width() - a.get_width()) // 2, 0))
            s.blit(b, ((s.get_width() - b.get_width()) // 2, 66))
            s.blit(c, ((s.get_width() - c.get_width()) // 2, 96))
            return s

        tex = self._text_tex((self.current, status, detail), msg)
        tex.draw(dstrect=((W - tex.width) // 2, (H - tex.height) // 2, tex.width, tex.height))

    def _draw_sources(self):
        names = self.finder.names if self.finder else [f.matched_name for f in self.feeds if f.matched_name]
        mapping = {f.matched_name: f.name for f in self.feeds if f.matched_name}
        lines = tuple(f"{n}   →  {mapping[n]}" if n in mapping else n for n in names) or ("(none found yet)",)

        def panel():
            rows = [self.font_mid.render("NDI SOURCES ON THE NETWORK", True, CYAN)]
            rows += [self.font_small.render(t, True, WHITE if "→" in t else (150, 170, 180)) for t in lines]
            rows.append(self.font_small.render("Edit config.json to change which source is which player.  S = close", True, CYAN_DIM))
            w = max(x.get_width() for x in rows) + 48
            h = sum(x.get_height() + 8 for x in rows) + 40
            s = pygame.Surface((w, h), pygame.SRCALPHA)
            s.fill((*BG, 235))
            pygame.draw.rect(s, CYAN_DIM, s.get_rect(), 1)
            y = 20
            for x in rows:
                s.blit(x, (24, y))
                y += x.get_height() + 8
            return s

        tex = self._text_tex(lines, panel)
        W, H = self.window.size
        tex.draw(dstrect=((W - tex.width) // 2, 100, tex.width, tex.height))

    # ---------------------------------------------------------------- main loop
    def run(self, stop_after: float | None = None):
        self.feeds[self.current].active = True
        t_end = time.monotonic() + stop_after if stop_after else None
        for f in self.feeds:
            f.start()
        if self.finder:
            self.finder.start()
        running = True
        while running:
            for ev in pygame.event.get():
                running = self.handle(ev) and running
            self.draw()
            if t_end:
                if time.monotonic() > t_end:
                    running = False
                elif int(time.monotonic() * 2) % 2 == 0 and not getattr(self, "_st_switched", 0) == int(time.monotonic()):
                    self._st_switched = int(time.monotonic())
                    self.select(self.current + 1)
        for f in self.feeds:
            f.stop()
        for f in self.feeds:
            f.join(timeout=1)
        pygame.quit()


def load_config(path: Path) -> dict:
    if not path.exists():
        # First run of the .exe: write the defaults so the coach can edit them.
        try:
            path.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        except OSError:
            pass
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except json.JSONDecodeError as e:
        raise FatalError(f"config.json has a typo (line {e.lineno}, column {e.colno}):\n{e.msg}\n\n{path}")
    if not cfg.get("players"):
        raise FatalError(f"config.json lists no players.\n\n{path}")
    return cfg


def selftest():
    """Used by the build machine: NDI loads, and the demo runs and switches for a few seconds.
    Writes selftest-result.txt (a windowed .exe has no console to print to)."""
    out = HERE / "selftest-result.txt"
    try:
        import NDIlib as ndi
        assert ndi.initialize(), "NDI did not initialise"
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        cfg["start_fullscreen"] = False
        app = App(cfg, demo=True)
        app.run(stop_after=4)
        out.write_text(f"SELFTEST OK: NDI loaded, demo ran, ended on {app.feeds[app.current].name}\n")
    except BaseException:
        import traceback
        out.write_text("SELFTEST FAILED\n" + traceback.format_exc())
        sys.exit(1)


def show_error(msg: str):
    if sys.stderr:
        print(msg, file=sys.stderr)
    try:
        from pygame._sdl2.video import messagebox
        messagebox("Coach POV Switcher", msg, error=True)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description="Full-screen NDI player-view switcher for the coach.")
    ap.add_argument("--config", default=str(HERE / "config.json"))
    ap.add_argument("--demo", action="store_true", help="fake feeds, no NDI needed")
    ap.add_argument("--windowed", action="store_true", help="start in a window instead of full screen")
    ap.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    # A copy of the .exe named with "demo" (or the Try demo shortcut) starts in demo mode.
    demo = args.demo or "demo" in Path(sys.executable if getattr(sys, "frozen", False) else sys.argv[0]).stem.lower()
    if args.selftest:
        return selftest()
    try:
        cfg = load_config(Path(args.config))
        if args.windowed:
            cfg["start_fullscreen"] = False
        App(cfg, demo=demo).run()
    except FatalError as e:
        show_error(str(e))
        sys.exit(1)
    except Exception:
        import traceback
        log = HERE / "error-log.txt"
        try:
            log.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        show_error(f"The app stopped because of an error.\nDetails were saved to:\n{log}")
        sys.exit(1)


if __name__ == "__main__":
    main()
