"""
JOEL-styled approval dialog. safety.py runs this as its own small process, so it can't clash with
the HUD window or JOEL's background threads.

Input (stdin, JSON): {"title": "...", "detail": "...", "timeout": 60}
Exit code: 0 = the user clicked "Allow", 1 = anything else (No, Esc, Enter, closed, timed out).

Run it directly to preview:  python joel_confirm.py
"""

import json
import sys
import tkinter as tk

BG = "#14111a"
PANEL = "#1e1922"
BORDER = "#5a2a32"
ACCENT = "#ff4d5a"
ACCENT_HOVER = "#ff6b76"
TEXT = "#e8e3ea"
MUTED = "#8a8190"
FONT = "Segoe UI"


def confirm_action(title, detail, timeout=60):
    """Show the dialog and block. True only if the user clicks Allow."""
    result = {"ok": False}
    remaining = {"s": int(timeout)}

    root = tk.Tk()
    root.title("JOEL - approval needed")  # not "J.O.E.L.": the HUD finds its own window by that title
    root.configure(bg=BG)
    root.attributes("-topmost", True)
    root.resizable(False, False)

    head = tk.Frame(root, bg=BG)
    head.pack(fill="x", padx=22, pady=(18, 10))
    tk.Label(head, text="●", bg=BG, fg=ACCENT, font=(FONT, 12)).pack(side="left")
    tk.Label(head, text="  " + title.upper(), bg=BG, fg=TEXT,
             font=(FONT, 10, "bold")).pack(side="left")

    box = tk.Frame(root, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
    box.pack(fill="x", padx=22)
    tk.Label(box, text=detail, bg=PANEL, fg=TEXT, justify="left", anchor="w",
             wraplength=420, font=(FONT, 10)).pack(fill="x", padx=16, pady=14)

    countdown = tk.Label(root, bg=BG, fg=MUTED, font=(FONT, 9))
    countdown.pack(anchor="w", padx=22, pady=(10, 0))

    def finish(ok):
        result["ok"] = ok
        root.destroy()

    btns = tk.Frame(root, bg=BG)
    btns.pack(fill="x", padx=22, pady=(12, 18))
    no_btn = tk.Button(btns, text="Don't Allow", width=12, bg=PANEL, fg=TEXT, relief="flat", bd=0,
                       activebackground="#2a2430", activeforeground=TEXT, cursor="hand2",
                       font=(FONT, 10), command=lambda: finish(False))
    no_btn.pack(side="right", ipady=4)
    yes_btn = tk.Button(btns, text="Allow", width=12, bg=ACCENT, fg="white", relief="flat", bd=0,
                        activebackground=ACCENT_HOVER, activeforeground="white", cursor="hand2",
                        font=(FONT, 10, "bold"), command=lambda: finish(True))
    yes_btn.pack(side="right", padx=(0, 10), ipady=4)

    def tick():
        if remaining["s"] <= 0:
            finish(False)
            return
        countdown.config(text=f"No answer in {remaining['s']}s means no.")
        remaining["s"] -= 1
        root.after(1000, tick)

    # Safe defaults: focus on "Don't Allow"; Enter, Esc and closing the window all mean no.
    # Only a mouse click on "Allow" approves - a misheard voice "yes" can't.
    root.bind("<Escape>", lambda e: finish(False))
    root.bind("<Return>", lambda e: finish(False))
    root.bind("<space>", lambda e: finish(False))
    root.protocol("WM_DELETE_WINDOW", lambda: finish(False))

    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 3
    root.geometry(f"+{x}+{y}")
    root.lift()
    root.focus_force()
    no_btn.focus_set()
    tick()
    root.mainloop()
    return result["ok"]


def main():
    if sys.stdin and not sys.stdin.isatty():
        data = json.loads(sys.stdin.read() or "{}")
    else:  # preview
        data = {"title": "JOEL wants to send an email",
                "detail": "To: jmrajan@gmail.com\nSubject: Hello\n\nHi Rajan, just dropping you a quick note."}
    ok = confirm_action(str(data.get("title", "JOEL needs your OK")), str(data.get("detail", "")),
                        int(data.get("timeout", 60)))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
