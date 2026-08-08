from __future__ import annotations

from tkinter import ttk


PALETTE = {
    "background": "#EEF2F6",
    "surface": "#FFFFFF",
    "surface_alt": "#E7ECF3",
    "surface_raised": "#F8FAFC",
    "primary": "#155EEF",
    "success": "#067647",
    "warning": "#B54708",
    "danger": "#B42318",
    "text": "#101828",
    "muted": "#667085",
    "border": "#D0D5DD",
    "focus": "#528BFF",
    "waiting": "#027A8A",
    "idle": "#475467",
}

FONT = ("Microsoft YaHei UI", 10)
FONT_SMALL = ("Microsoft YaHei UI", 9)
FONT_HEADING = ("Microsoft YaHei UI", 12, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 16, "bold")
FONT_MONO = ("Consolas", 9)


def apply_theme(root) -> ttk.Style:
    root.configure(background=PALETTE["background"])
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    style.configure(".", font=FONT, background=PALETTE["background"], foreground=PALETTE["text"])
    style.configure("Surface.TFrame", background=PALETTE["surface"])
    style.configure("Card.TFrame", background=PALETTE["surface_raised"], bordercolor=PALETTE["border"], relief="solid")
    style.configure("Header.TFrame", background=PALETTE["text"])
    style.configure("HeaderTitle.TLabel", background=PALETTE["text"], foreground="#FFFFFF", font=FONT_TITLE)
    style.configure("HeaderMeta.TLabel", background=PALETTE["text"], foreground="#D5DBE1", font=FONT_SMALL)
    style.configure("PanelTitle.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"], font=FONT_HEADING)
    style.configure("Muted.TLabel", background=PALETTE["surface"], foreground=PALETTE["muted"], font=FONT_SMALL)
    style.configure("Help.TLabel", background=PALETTE["surface"], foreground=PALETTE["muted"], font=FONT_SMALL, padding=(0, 2))
    style.configure("RoundSummary.TLabel", background=PALETTE["surface"], foreground=PALETTE["text"], font=(FONT[0], 10, "bold"), padding=(8, 5))
    style.configure("CardTitle.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["text"], font=FONT_HEADING)
    style.configure("CardMuted.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["muted"], font=FONT_SMALL)
    style.configure("Status.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["primary"], font=FONT)
    status_font = (FONT[0], 9, "bold")
    status_padding = (9, 4)
    style.configure("StatusIdle.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["idle"], font=status_font, padding=status_padding)
    style.configure("StatusRunning.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["primary"], font=status_font, padding=status_padding)
    style.configure("StatusWaiting.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["waiting"], font=status_font, padding=status_padding)
    style.configure("StatusSuccess.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["success"], font=status_font, padding=status_padding)
    style.configure("StatusError.TLabel", background=PALETTE["surface_raised"], foreground=PALETTE["danger"], font=status_font, padding=status_padding)
    style.configure("Live.TLabel", background=PALETTE["danger"], foreground="#FFFFFF", font=(FONT[0], 9, "bold"), padding=(8, 3))
    style.configure("Dry.TLabel", background=PALETTE["primary"], foreground="#FFFFFF", font=(FONT[0], 9, "bold"), padding=(8, 3))
    style.configure("Primary.TButton", background=PALETTE["primary"], foreground="#FFFFFF", padding=(14, 8))
    style.map("Primary.TButton", background=[("active", PALETTE["focus"]), ("disabled", PALETTE["border"])])
    style.configure("Danger.TButton", background=PALETTE["danger"], foreground="#FFFFFF", padding=(14, 8))
    style.map("Danger.TButton", background=[("active", "#8F1D14"), ("disabled", PALETTE["border"])])
    style.configure("TButton", padding=(10, 7))
    style.configure("TEntry", padding=6, fieldbackground=PALETTE["surface"])
    style.configure("TCombobox", padding=5)
    style.configure("Treeview", rowheight=28, background=PALETTE["surface"], fieldbackground=PALETTE["surface"], bordercolor=PALETTE["border"], font=FONT_SMALL)
    style.configure("Treeview.Heading", background=PALETTE["surface_alt"], foreground=PALETTE["text"], font=(FONT[0], 9, "bold"), padding=6)
    style.map("Treeview", background=[("selected", PALETTE["primary"])], foreground=[("selected", "#FFFFFF")])
    style.configure("TNotebook", background=PALETTE["background"], borderwidth=0)
    style.configure("TNotebook.Tab", padding=(12, 7), font=FONT_SMALL)
    style.configure("TLabelframe", background=PALETTE["surface"], bordercolor=PALETTE["border"], relief="solid")
    style.configure("TLabelframe.Label", background=PALETTE["surface"], foreground=PALETTE["text"], font=FONT_HEADING)
    return style
