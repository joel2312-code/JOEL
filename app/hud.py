"""
The J.O.E.L. HUD - a futuristic heads-up display.

Colours show his state: blue = listening, amber = thinking, cyan = speaking, red = problem.
Left panel: live system stats. Centre: arc reactor. Right panel: conversation log.
Bottom: audio waveform. Uses only tkinter (built into Python).
"""

import ctypes
import datetime
import math
import platform
import queue
import random
import time
import tkinter as tk

SYSTEM = platform.system()
FONT = "Consolas" if SYSTEM == "Windows" else ("Menlo" if SYSTEM == "Darwin" else "DejaVu Sans Mono")

BACKGROUND = "#03070d"
GRID = "#0a1724"
PANEL = "#06111c"
TEXT_DIM = "#4d7390"
TEXT = "#bfeaff"
USER_TEXT = "#7fa8c4"
COLOURS = {
    "booting": "#3a7bd5",
    "listening": "#1fb6ff",
    "thinking": "#ffb020",
    "speaking": "#4dffe1",
    "error": "#ff4d5e",
    "awake": "#5dffa0",
    "translating": "#c77dff",
}
THEMES = {
    "cosmos": dict(COLOURS, listening="#8ea6ff", awake="#8ea6ff", speaking="#ffc48c", thinking="#ffc48c", booting="#8ea6ff"),
    "orchid": dict(COLOURS, listening="#ff3ea5", awake="#ff3ea5", speaking="#ffb066", thinking="#ffb066", booting="#ff3ea5"),
    "ember": dict(COLOURS, listening="#ff3b30", awake="#ff3b30", speaking="#ff9a62", thinking="#ff9a62", booting="#ff3b30"),
    "copper": dict(COLOURS, listening="#ff9447", awake="#ff9447", speaking="#74d3c6", thinking="#74d3c6", booting="#ff9447"),
    "citrus": dict(COLOURS, listening="#c4ee37", awake="#c4ee37", speaking="#4fd68c", thinking="#4fd68c", booting="#c4ee37"),
    "moss": dict(COLOURS, listening="#7ed48a", awake="#7ed48a", speaking="#f0cf85", thinking="#f0cf85", booting="#7ed48a"),
    "lagoon": dict(COLOURS, listening="#2fdcc6", awake="#2fdcc6", speaking="#ffcf7a", thinking="#ffcf7a", booting="#2fdcc6"),
    "arctic": dict(COLOURS, listening="#d2ecff", awake="#d2ecff", speaking="#5fa8ff", thinking="#5fa8ff", booting="#d2ecff"),
    "cobalt": dict(COLOURS, listening="#6391ff", awake="#6391ff", speaking="#ffe066", thinking="#ffe066", booting="#6391ff"),
    "plum": dict(COLOURS, listening="#b698ff", awake="#b698ff", speaking="#ff97c2", thinking="#ff97c2", booting="#b698ff"),
    "mono": dict(COLOURS, listening="#f0f0f2", awake="#f0f0f2", speaking="#8d929c", thinking="#8d929c", booting="#f0f0f2"),
    "paper": dict(COLOURS, listening="#d8371b", awake="#d8371b", speaking="#1d68dc", thinking="#1d68dc", booting="#d8371b"),
    "sand": dict(COLOURS, listening="#b3431b", awake="#b3431b", speaking="#22706a", thinking="#22706a", booting="#b3431b"),
}
STATUS_TEXT = {
    "booting": "INITIALISING SYSTEMS",
    "listening": "LISTENING  //  SAY \"JOEL\"",
    "thinking": "PROCESSING REQUEST",
    "speaking": "TRANSMITTING",
    "error": "ATTENTION REQUIRED",
    "awake": "GO AHEAD  //  NO NEED TO SAY \"JOEL\"",
    "translating": "TRANSLATING",
}
TIPS = [
    "Click the reactor to talk without saying \"Joel\"",
    "Try: \"Joel, learn my voice\"",
    "Try: \"Joel, focus for 25 minutes\"",
    "Try: \"Joel, summarise what I've selected\"",
    "Try: \"Joel, flip a coin\"",
    "Just start talking to interrupt me",
    "Press Esc or click the reactor to interrupt me",
    "Try: \"Joel, good morning\" for a briefing",
    "Try: \"Joel, remind me at 5 pm to call Mum\"",
    "Try: \"Joel, remember that my favourite colour is blue\"",
    "Try: \"Joel, what's the latest football news?\"",
    "Try: \"Joel, open my latest download\"",
    "Try: \"Joel, switch to the YouTube tab\"",
    "Try: \"Joel, set a timer for 10 minutes\"",
    "Try: \"Joel, take a screenshot\"",
    "Try: \"Joel, play some lofi on YouTube\"",
    "Try: \"Joel, what can you do?\"",
    "You can also type commands in the box below",
    "Right-click the reactor for mini mode",
    "Try: \"Hey Joel, study mode\"",
    "Try: \"Hey Joel, what's on my screen?\"",
    "Try: \"Hey Joel, translate to Spanish\"",
    "Try: \"Hey Joel, change the theme to iron\"",
    "Try: \"Hey Joel, tidy up my downloads\"",
    "Try: \"Hey Joel, what's in my school notes about photosynthesis?\"",
]


def mix(colour, factor, base=BACKGROUND):
    """Blend a #rrggbb colour towards the background (factor 0 = background, 1 = colour)."""
    c = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(base[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02x}{:02x}{:02x}".format(*(int(bb + (cc - bb) * max(0.0, min(1.0, factor))) for cc, bb in zip(c, b)))


from features import SystemStats  # noqa: E402  (shared with the proactive monitor)


# ===================================================================================== HUD
class HUD:
    def __init__(self, events: queue.Queue, on_close, on_text=None, on_talk=None, on_stop=None):
        self.events = events
        self.on_text, self.on_talk, self.on_stop = on_text, on_talk, on_stop
        self.reminders = []
        self.mini = False
        self.news, self.news_width = "", 0
        self.state = "booting"
        self.frame = 0
        self.started = time.time()
        self.stats = SystemStats()
        self.info = {"brain": "--", "ears": "--", "city": "--", "weather": "--", "speaker": "--"}
        self.log = []            # [(who, text)]
        self.typing = None       # [index into log, characters shown]
        self.log_dirty = True
        self.wave = [0.0] * 48
        self.size = (0, 0)
        self.colour = COLOURS["booting"]

        self.root = tk.Tk()
        self.root.title("J.O.E.L.")
        self.root.configure(bg=BACKGROUND)
        self.root.geometry("1100x700")
        self.root.minsize(600, 600)
        self.root.protocol("WM_DELETE_WINDOW", on_close)
        try:
            self.root.attributes("-alpha", 0.96)
        except tk.TclError:
            pass

        self._set_icon()
        self.canvas = tk.Canvas(self.root, bg=BACKGROUND, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        # command box
        self.placeholder = "Type a command and press Enter…"
        self.entry = tk.Entry(self.canvas, bg=PANEL, fg=TEXT_DIM, insertbackground=TEXT, relief="flat",
                              font=(FONT, 12), highlightthickness=1)
        self.entry.insert(0, self.placeholder)
        self.entry.bind("<FocusIn>", self._entry_focus)
        self.entry.bind("<FocusOut>", self._entry_blur)
        self.entry.bind("<Return>", self._entry_submit)
        self.entry_window = self.canvas.create_window(0, 0, window=self.entry, anchor="center", tags="entry")
        self.canvas.bind("<Button-1>", self._clicked)
        self.canvas.bind("<Button-3>", lambda _e: self.set_mini(not self.mini))  # right-click: mini mode
        self.root.bind("<Escape>", lambda _e: self.on_stop and self.on_stop())
        self.root.after(30, self._tick)

    # ---------------------------------------------------------------------------- input
    def _set_icon(self):
        try:
            import features
            png, _ = features.icon_files()
            self._icon = tk.PhotoImage(file=str(png))
            self.root.iconphoto(True, self._icon)
            if SYSTEM == "Windows":  # use JOEL's own icon in the taskbar, not Python's
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JOEL.Assistant")
        except Exception as error:
            print(f"[hud] icon: {error}")

    def set_mini(self, mini):
        """Small, always-on-top reactor in the corner (right-click to switch back)."""
        self.mini = mini
        try:
            self.root.attributes("-topmost", mini)
        except tk.TclError:
            pass
        if mini:
            self._full_geometry = self.root.geometry()
            self.root.minsize(180, 200)
            x = self.root.winfo_screenwidth() - 250
            self.root.geometry(f"230x250+{x}+60")
            self.canvas.itemconfigure(self.entry_window, state="hidden")
        else:
            self.root.minsize(600, 600)
            self.root.geometry(getattr(self, "_full_geometry", "1100x700"))
            self.canvas.itemconfigure(self.entry_window, state="normal")
        self.size = (0, 0)  # force a redraw

    def _entry_focus(self, _event):
        if self.entry.get() == self.placeholder:
            self.entry.delete(0, "end")
            self.entry.config(fg=TEXT)

    def _entry_blur(self, _event):
        if not self.entry.get():
            self.entry.insert(0, self.placeholder)
            self.entry.config(fg=TEXT_DIM)

    def _entry_submit(self, _event):
        text = self.entry.get().strip()
        if text and text != self.placeholder and self.on_text:
            self.on_text(text)
        self.entry.delete(0, "end")

    def _clicked(self, event):
        self.canvas.focus_set()  # click away from the command box
        L = self._layout()
        if math.hypot(event.x - L["cx"], event.y - L["cy"]) <= L["r"] and self.on_talk:
            self.on_talk()

    def run(self):
        self.root.mainloop()

    def close(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    # ---------------------------------------------------------------------------- events
    def _handle_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "state":
                    self.state = value
                elif kind == "you":
                    self._add_log("YOU", value, typed=False)
                elif kind == "joel":
                    self._add_log("JOEL", value, typed=True)
                elif kind == "sys":
                    self._add_log("SYSTEM", value, typed=True)
                elif kind == "reminders":
                    self.reminders = value or []
                elif kind == "theme" and value in THEMES:
                    COLOURS.update(THEMES[value])
                    self.size = (0, 0)
                elif kind == "mini":
                    self.set_mini(bool(value))
                elif kind == "news" and value:
                    import tkinter.font as tkfont
                    self.news = "   ◆   ".join(value)
                    self.news_width = tkfont.Font(family=FONT, size=9).measure(self.news)
                elif kind == "info" and isinstance(value, dict):
                    self.info.update(value)
                elif kind == "quit":
                    self.close()
                    return False
        except queue.Empty:
            pass
        return True

    def _add_log(self, who, text, typed):
        self.log.append((who, text))
        self.log = self.log[-14:]
        self.typing = [len(self.log) - 1, 0] if typed else None
        self.log_dirty = True

    # ---------------------------------------------------------------------------- layout
    def _layout(self):
        w, h = max(self.canvas.winfo_width(), 150), max(self.canvas.winfo_height(), 150)
        if self.mini:
            return {"w": w, "h": h, "top": 6, "bottom": h - 6, "left": None, "right": None,
                    "cx": w / 2, "cy": h / 2 - 10, "r": min(w, h) * 0.36}
        side = int(w * 0.25) if w >= 860 else 0
        return {
            "w": w, "h": h, "top": 54, "bottom": h - 118,
            "left": (18, 70, 18 + side - 24, h - 136) if side else None,
            "right": (w - side + 6, 70, w - 18, h - 136) if side else None,
            "cx": w / 2, "cy": 54 + (h - 118 - 54) / 2 - (14 if side else 26),
            "r": min((w - 2 * side) * 0.42, (h - 118 - 54) * (0.37 if side else 0.32)),
        }

    # ------------------------------------------------------------------------- animation
    def _tick(self):
        if not self._handle_events():
            return
        self.stats.update()
        colour = COLOURS.get(self.state, COLOURS["listening"])
        size = (self.canvas.winfo_width(), self.canvas.winfo_height())
        if size != self.size or colour != self.colour:
            self.size, self.colour = size, colour
            self._draw_static()
            self.log_dirty = True
        if self.typing:
            index, shown = self.typing
            self.typing[1] = shown + 3
            if self.typing[1] >= len(self.log[index][1]):
                self.typing = None
            self.log_dirty = True
        if self.log_dirty and not self.mini:
            self._draw_log()
        elif self.mini:
            self.canvas.delete("log")
            self.log_dirty = False
        self.canvas.delete("dyn")
        layout = self._layout()
        entry_width = min(layout["w"] * 0.62, 700)
        self.canvas.coords(self.entry_window, layout["cx"], layout["h"] - 30)
        self.canvas.itemconfigure(self.entry_window, width=entry_width, height=30)
        self.entry.config(highlightcolor=colour, highlightbackground=mix(colour, 0.4))
        self._draw_reactor(layout)
        if not self.mini:
            self._draw_top(layout)
            self._draw_stats(layout)
            self._draw_wave(layout)
            self._draw_scanline(layout)
            self._draw_ticker(layout)
        self.canvas.tag_raise("log")
        self.canvas.tag_raise("entry")
        self.frame += 1
        self.root.after(33, self._tick)

    # --------------------------------------------------------------------------- static
    def _draw_static(self):
        c, L, col = self.canvas, self._layout(), self.colour
        c.delete("static")
        w, h = L["w"], L["h"]
        if self.mini:
            for (x, y, dx, dy) in ((6, 6, 1, 1), (w - 6, 6, -1, 1), (6, h - 6, 1, -1), (w - 6, h - 6, -1, -1)):
                c.create_line(x, y, x + 18 * dx, y, fill=col, width=2, tags="static")
                c.create_line(x, y, x, y + 18 * dy, fill=col, width=2, tags="static")
            c.tag_lower("static")
            return
        for x in range(0, w, 40):
            c.create_line(x, 0, x, h, fill=GRID, tags="static")
        for y in range(0, h, 40):
            c.create_line(0, y, w, y, fill=GRID, tags="static")
        # header and footer rules
        c.create_line(18, L["top"], w - 18, L["top"], fill=mix(col, 0.35), tags="static")
        c.create_line(18, L["bottom"], w - 18, L["bottom"], fill=mix(col, 0.35), tags="static")
        # corner brackets
        for (x, y, dx, dy) in ((10, 10, 1, 1), (w - 10, 10, -1, 1), (10, h - 10, 1, -1), (w - 10, h - 10, -1, -1)):
            c.create_line(x, y, x + 34 * dx, y, fill=col, width=2, tags="static")
            c.create_line(x, y, x, y + 34 * dy, fill=col, width=2, tags="static")
        # side panels
        for box, title in ((L["left"], "SYSTEM DIAGNOSTICS"), (L["right"], "COMMUNICATIONS LOG")):
            if not box:
                continue
            x1, y1, x2, y2 = box
            c.create_polygon(x1 + 14, y1, x2, y1, x2, y2 - 14, x2 - 14, y2, x1, y2, x1, y1 + 14,
                             fill=PANEL, outline=mix(col, 0.45), tags="static")
            c.create_line(x1 + 14, y1, x1 + 120, y1, fill=col, width=3, tags="static")
            c.create_text(x1 + 16, y1 + 18, text=title, anchor="w", fill=col,
                          font=(FONT, 10, "bold"), tags="static")
            c.create_line(x1 + 16, y1 + 32, x2 - 16, y1 + 32, fill=mix(col, 0.25), tags="static")
        c.tag_lower("static")

    # ------------------------------------------------------------------------- top bar
    def _draw_top(self, L):
        c, col = self.canvas, self.colour
        now = datetime.datetime.now()
        c.create_text(30, 27, text="J.O.E.L.", anchor="w", fill=col,
                      font=(FONT, 17, "bold"), tags="dyn")
        if L["w"] >= 700:
            c.create_text(200, 29, text="JUST A RATHER VERY INTELLIGENT SYSTEM", anchor="w",
                          fill=TEXT_DIM, font=(FONT, 9), tags="dyn")
        c.create_text(L["w"] - 30, 22, text=now.strftime("%I:%M:%S %p").lstrip("0"), anchor="e", fill=TEXT,
                      font=(FONT, 15, "bold"), tags="dyn")
        c.create_text(L["w"] - 30, 41, text=now.strftime("%A %d %B %Y").upper(), anchor="e",
                      fill=TEXT_DIM, font=(FONT, 8), tags="dyn")
        # blinking status light
        on = (self.frame // 15) % 2 == 0 or self.state != "listening"
        c.create_oval(L["w"] / 2 - 90, 22, L["w"] / 2 - 80, 32, fill=col if on else mix(col, 0.3),
                      outline="", tags="dyn")
        c.create_text(L["w"] / 2 - 72, 27, text="ONLINE" if self.state != "error" else "FAULT",
                      anchor="w", fill=col, font=(FONT, 9, "bold"), tags="dyn")

    # ------------------------------------------------------------------------ reactor
    def _draw_reactor(self, L):
        c, col, t = self.canvas, self.colour, self.frame
        cx, cy, R = L["cx"], L["cy"], L["r"]
        speed = {"thinking": 3.2, "speaking": 1.6, "booting": 2.0}.get(self.state, 0.7)
        if self.state == "speaking":
            pulse = 1 + 0.10 * abs(math.sin(t * 0.33)) + 0.04 * random.random()
        elif self.state == "thinking":
            pulse = 1 + 0.05 * math.sin(t * 0.4)
        else:
            pulse = 1 + 0.025 * math.sin(t * 0.08)

        def oval(r, **kw):
            c.create_oval(cx - r, cy - r, cx + r, cy + r, tags="dyn", **kw)

        def arc(r, start, extent, **kw):
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=extent, style="arc", tags="dyn", **kw)

        # radar sweep with fading trail
        sweep = (-t * speed * 2.2) % 360
        for i in range(10):
            c.create_arc(cx - R * 0.98, cy - R * 0.98, cx + R * 0.98, cy + R * 0.98,
                         start=sweep + i * 4, extent=4.5, style="pieslice", outline="",
                         fill=mix(col, 0.16 * (1 - i / 10)), tags="dyn")

        # outer tick ring (slowly rotating), with major ticks
        for i in range(120):
            angle = math.radians(i * 3 + t * 0.15)
            major = i % 10 == 0
            r1, r2 = R * (0.93 if major else 0.965), R
            c.create_line(cx + r1 * math.cos(angle), cy + r1 * math.sin(angle),
                          cx + r2 * math.cos(angle), cy + r2 * math.sin(angle),
                          fill=mix(col, 0.8 if major else 0.32), width=2 if major else 1, tags="dyn")
        oval(R * 1.03, outline=mix(col, 0.25))

        # triangle markers riding the outer ring
        for k in range(3):
            a = math.radians(-t * speed * 0.9 + k * 120)
            px, py = cx + R * 1.06 * math.cos(a), cy + R * 1.06 * math.sin(a)
            ix, iy = cx + R * 0.99 * math.cos(a), cy + R * 0.99 * math.sin(a)
            nx, ny = -math.sin(a) * 6, math.cos(a) * 6
            c.create_polygon(px + nx, py + ny, px - nx, py - ny, ix, iy, fill=col, outline="", tags="dyn")

        # segmented rotating rings
        rings = ((0.84, 3, 64, 4, 1.0), (0.72, 6, 34, 3, -1.4), (0.62, 2, 120, 8, 0.8), (0.52, 12, 18, 2, -2.2))
        for n, (scale, count, extent, width, direction) in enumerate(rings):
            r = R * scale
            oval(r, outline=mix(col, 0.14))
            for s in range(count):
                start = (t * speed * direction + s * 360 / count + n * 17) % 360
                arc(r, start, extent, outline=mix(col, 0.95 - n * 0.12), width=width)

        # inner hex frame
        hex_r = R * 0.40
        points = []
        for k in range(6):
            a = math.radians(60 * k + 30 + t * speed * 0.3)
            points += [cx + hex_r * math.cos(a), cy + hex_r * math.sin(a)]
        c.create_polygon(*points, outline=mix(col, 0.5), fill="", width=1, tags="dyn")

        # glowing core
        for size, strength in ((0.36, 0.10), (0.31, 0.18), (0.26, 0.32), (0.21, 0.55), (0.16, 0.85)):
            oval(R * size * pulse, fill=mix(col, strength), outline="")
        oval(R * 0.10 * pulse, fill=mix("#ffffff", 0.95, col), outline="")
        for k in range(8):  # spokes
            a = math.radians(k * 45 + t * speed)
            r1, r2 = R * 0.17 * pulse, R * 0.25 * pulse
            c.create_line(cx + r1 * math.cos(a), cy + r1 * math.sin(a), cx + r2 * math.cos(a),
                          cy + r2 * math.sin(a), fill=mix(col, 0.9), width=2, tags="dyn")

        # status
        dots = "." * (1 + (t // 10) % 3) if self.state in ("thinking", "booting") else ""
        status = STATUS_TEXT.get(self.state, "")
        if self.state == "listening" and self.info.get("wake"):
            status = f"LISTENING  //  SAY \"{self.info['wake']}\""
        if self.state == "translating" and self.info.get("translating"):
            status = f"TRANSLATING  //  {self.info['translating']}"
        if self.mini:
            status = {"listening": "LISTENING", "awake": "GO AHEAD", "thinking": "THINKING",
                      "speaking": "SPEAKING", "error": "ERROR", "booting": "STARTING",
                      "translating": "TRANSLATING"}.get(self.state, "")
            c.create_text(cx, cy + R * 1.2, text=status + dots, fill=col, font=(FONT, 9, "bold"), tags="dyn")
            return
        c.create_text(cx, cy + R * 1.14, text=status + dots, fill=col,
                      font=(FONT, 12, "bold"), tags="dyn")
        if self.state in ("listening", "awake"):
            tip = TIPS[(int(time.time()) // 7) % len(TIPS)]
            c.create_text(cx, cy + R * 1.14 + 22, text=tip, fill=TEXT_DIM, font=(FONT, 9), tags="dyn")

    # -------------------------------------------------------------------------- stats
    def _draw_stats(self, L):
        if not L["left"]:
            return
        c, col = self.canvas, self.colour
        x1, y1, x2, _ = L["left"]
        s = self.stats
        uptime = int(time.time() - self.started)
        bars = [
            ("CPU", s.cpu, f"{s.cpu:.0f}%" if s.cpu is not None else "--"),
            ("MEMORY", s.memory, f"{s.memory:.0f}%" if s.memory is not None else "--"),
            ("POWER", s.battery, (f"{s.battery:.0f}%" + (" AC" if s.charging else "")) if s.battery is not None else "MAINS"),
        ]
        y = y1 + 58
        for label, value, text in bars:
            c.create_text(x1 + 16, y, text=label, anchor="w", fill=TEXT_DIM, font=(FONT, 9), tags="dyn")
            c.create_text(x2 - 16, y, text=text, anchor="e", fill=TEXT, font=(FONT, 9, "bold"), tags="dyn")
            segments, width = 20, (x2 - x1 - 32)
            lit = int(round((value or 0) / 100 * segments))
            for i in range(segments):
                sx = x1 + 16 + i * width / segments
                warn = label != "POWER" and i >= 16 or label == "POWER" and i < 4
                fill = (COLOURS["error"] if warn else col) if i < lit else mix(col, 0.12)
                c.create_rectangle(sx, y + 10, sx + width / segments - 3, y + 20, fill=fill, outline="", tags="dyn")
            y += 46
        rows = [("SESSION", f"{uptime // 3600:02d}:{uptime % 3600 // 60:02d}:{uptime % 60:02d}"),
                ("CORE", self.info.get("brain", "--")), ("AUDIO", self.info.get("ears", "--")),
                ("LOCATION", str(self.info.get("city", "--")).upper()),
                ("WEATHER", self.info.get("weather", "--")),
                ("SPEAKER", str(self.info.get("speaker", "--")).upper())]
        y += 4
        c.create_line(x1 + 16, y - 10, x2 - 16, y - 10, fill=mix(col, 0.25), tags="dyn")
        for label, value in rows:
            c.create_text(x1 + 16, y, text=label, anchor="w", fill=TEXT_DIM, font=(FONT, 9), tags="dyn")
            value = str(value).split("/")[-1][:22]
            c.create_text(x2 - 16, y, text=value, anchor="e", fill=TEXT, font=(FONT, 9), tags="dyn")
            y += 22
        # reminders & timers
        y += 6
        c.create_line(x1 + 16, y - 10, x2 - 16, y - 10, fill=mix(col, 0.25), tags="dyn")
        c.create_text(x1 + 16, y + 2, text="TIMERS & REMINDERS", anchor="w", fill=col,
                      font=(FONT, 9, "bold"), tags="dyn")
        y += 22
        if not self.reminders:
            c.create_text(x1 + 16, y, text="none set", anchor="w", fill=TEXT_DIM, font=(FONT, 9), tags="dyn")
            y += 20
        for item in self.reminders[:4]:
            if y > L["left"][3] - 20:
                break
            if item.get("kind") in ("timer", "focus"):
                left = max(0, int(item["due"] - time.time()))
                when = f"{left // 3600}:{left % 3600 // 60:02d}:{left % 60:02d}" if left >= 3600 \
                    else f"{left // 60:02d}:{left % 60:02d}"
            else:
                due = datetime.datetime.fromtimestamp(item["due"])
                when = due.strftime("%I:%M %p").lstrip("0") if due.date() == datetime.date.today() \
                    else due.strftime("%a %I:%M %p").replace(" 0", " ")
            c.create_text(x1 + 16, y, text="• " + item["text"][:18],
                          anchor="w", fill=TEXT, font=(FONT, 9), tags="dyn")
            c.create_text(x2 - 16, y, text=when, anchor="e", fill=col, font=(FONT, 9, "bold"), tags="dyn")
            y += 20
        # little live hex readout for flavour
        if y + 30 < L["left"][3]:
            code = " ".join(f"{random.randint(0, 255):02X}" for _ in range(6)) if self.state == "thinking" \
                else " ".join(f"{(self.frame // 8 + i * 37) % 256:02X}" for i in range(6))
            c.create_text(x1 + 16, L["left"][3] - 22, text=code, anchor="w", fill=mix(col, 0.45),
                          font=(FONT, 9), tags="dyn")

    # ------------------------------------------------------------------------- log
    def _draw_log(self):
        c = self.canvas
        c.delete("log")
        L = self._layout()
        if not L["right"]:
            if self.log:  # compact mode: last line under the reactor
                who, text = self.log[-1]
                shown = text[: self.typing[1]] if self.typing and self.typing[0] == len(self.log) - 1 else text
                c.create_text(L["cx"], L["bottom"] - 4, text=f"{who}: {shown}", fill=TEXT,
                              width=L["w"] - 60, font=(FONT, 10), anchor="s", tags="log")
            return
        x1, y1, x2, y2 = L["right"]
        y = y2 - 16
        for index in range(len(self.log) - 1, -1, -1):
            who, text = self.log[index]
            if self.typing and self.typing[0] == index:
                text = text[: self.typing[1]] + ("█" if self.frame % 10 < 5 else "")
            item = c.create_text(x1 + 18, y, text=text, anchor="sw", width=x2 - x1 - 34,
                                 fill={"JOEL": TEXT, "SYSTEM": mix(self.colour, 0.7)}.get(who, USER_TEXT),
                                 font=(FONT, 10), tags="log")
            top = c.bbox(item)[1]
            label = c.create_text(x1 + 18, top - 4, text=f"> {who}", anchor="sw",
                                  fill=self.colour if who in ("JOEL", "SYSTEM") else TEXT_DIM,
                                  font=(FONT, 8, "bold"), tags="log")
            y = c.bbox(label)[1] - 10
            if y < y1 + 50:
                c.delete(item)
                c.delete(label)
                break

    # ------------------------------------------------------------------------ waveform
    def _draw_wave(self, L):
        c, col, t = self.canvas, self.colour, self.frame
        n = len(self.wave)
        for i in range(n):
            if self.state == "speaking":
                target = 0.25 + 0.75 * random.random() * (0.6 + 0.4 * math.sin(i * 0.5 + t * 0.3))
            elif self.state == "thinking":
                target = 0.18 + 0.12 * math.sin(i * 0.6 - t * 0.35)
            else:
                target = 0.06 + 0.05 * math.sin(i * 0.35 + t * 0.12)
            self.wave[i] += (target - self.wave[i]) * 0.35
        mid, height = L["bottom"] + 34, 22
        width = min(L["w"] * 0.6, 620)
        x0 = L["cx"] - width / 2
        step = width / n
        for i, v in enumerate(self.wave):
            x = x0 + i * step
            fade = 1 - abs(i - n / 2) / (n / 2) * 0.6
            c.create_rectangle(x, mid - v * height, x + step - 3, mid + v * height,
                               fill=mix(col, 0.9 * fade), outline="", tags="dyn")
        c.create_text(26, mid, text="AUDIO", anchor="w", fill=TEXT_DIM, font=(FONT, 9), tags="dyn")
        c.create_text(L["w"] - 26, mid, text="MIC ACTIVE" if self.state == "listening" else "VOICE OUT"
                      if self.state == "speaking" else "STANDBY", anchor="e", fill=col, font=(FONT, 9, "bold"),
                      tags="dyn")

    def _draw_ticker(self, L):
        if not self.news:
            return
        span = L["w"] - 60
        x = L["w"] - 30 - (self.frame * 1.6) % (self.news_width + span)
        self.canvas.create_text(x, 62, text=self.news, anchor="w", fill=mix(self.colour, 0.55),
                                font=(FONT, 9), tags="dyn")
        # fade the ends so text slides in and out under the frame
        self.canvas.create_rectangle(0, 55, 30, 69, fill=BACKGROUND, outline="", tags="dyn")
        self.canvas.create_rectangle(L["w"] - 30, 55, L["w"], 69, fill=BACKGROUND, outline="", tags="dyn")
        self.canvas.create_text(26, 62, text="NEWS", anchor="e", fill=self.colour, font=(FONT, 7, "bold"), tags="dyn")

    def _draw_scanline(self, L):
        y = L["top"] + (self.frame * 3) % max(1, L["bottom"] - L["top"])
        self.canvas.create_line(18, y, L["w"] - 18, y, fill=mix(self.colour, 0.12), tags="dyn")
