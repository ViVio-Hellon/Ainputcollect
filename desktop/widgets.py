"""窓の部品 ── 表・スクロール・詳細30項目・裏で動かす仕組み"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Optional, Sequence

from . import theme


# ------------------------------------------------------------------
# 裏で動かす（共有フォルダーを読む・確かめる など、待たせるもの）
# ------------------------------------------------------------------
class Background:
    """仕事を別スレッドで走らせ、終わったら**窓のスレッドで** `done` を呼ぶ。

    tkinter は窓を作ったスレッド以外から触ると壊れる。別スレッドは結果を列に置くだけにして、
    窓のスレッドが `after` で取りに来る。
    """

    POLL_MS = 60

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self._queue: "queue.Queue[tuple[Callable, Any, Optional[BaseException]]]" = queue.Queue()
        self._polling = False

    def run(self, work: Callable[[], Any], done: Callable[[Any, Optional[BaseException]], None]) -> None:
        def target() -> None:
            try:
                value = work()
            except BaseException as exc:  # noqa: BLE001 - 窓のスレッドで扱う
                self._queue.put((done, None, exc))
            else:
                self._queue.put((done, value, None))

        threading.Thread(target=target, name="desktop-work", daemon=True).start()
        if not self._polling:
            self._polling = True
            self.root.after(self.POLL_MS, self._poll)

    def _poll(self) -> None:
        try:
            while True:
                done, value, error = self._queue.get_nowait()
                done(value, error)
        except queue.Empty:
            pass
        try:
            self.root.after(self.POLL_MS, self._poll)
        except tk.TclError:
            self._polling = False  # 窓が閉じた


# ------------------------------------------------------------------
# 表（Treeview ＋ 縦横のスクロール）
# ------------------------------------------------------------------
class Table(ttk.Frame):
    """表。列は (見出し, 幅, 寄せ) の並び。行は文字の並び（tag を付けられる）。"""

    def __init__(self, master: tk.Misc, *, height: int = 12, on_select: Optional[Callable[[int], None]] = None,
                 on_open: Optional[Callable[[int], None]] = None) -> None:
        super().__init__(master)
        self.tree = ttk.Treeview(self, show="headings", height=height, selectmode="browse")
        ys = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._on_select = on_select
        self._on_open = on_open
        self.tree.bind("<<TreeviewSelect>>", self._selected)
        self.tree.bind("<Double-1>", self._opened)
        self.tree.bind("<Return>", self._opened)

    def set_columns(self, columns: Sequence[tuple]) -> None:
        ids = [f"c{i}" for i in range(len(columns))]
        self.tree.configure(columns=ids)
        for cid, col in zip(ids, columns):
            heading, width = col[0], col[1]
            anchor = col[2] if len(col) > 2 else "w"
            self.tree.heading(cid, text=heading, anchor=anchor)
            self.tree.column(cid, width=width, minwidth=40, anchor=anchor, stretch=False)

    def set_rows(self, rows: Sequence[Sequence[Any]], tags: Optional[Sequence[Sequence[str]]] = None) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, row in enumerate(rows):
            self.tree.insert("", "end", iid=str(i), values=[("" if v is None else str(v)) for v in row],
                             tags=tuple(tags[i]) if tags else ())

    def select(self, index: int, *, notify: bool = False) -> None:
        iid = str(index)
        if not self.tree.exists(iid):
            self.tree.selection_remove(self.tree.selection())
            return
        handler, self._on_select = self._on_select, (self._on_select if notify else None)
        try:
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)
            self.update_idletasks()
        finally:
            self._on_select = handler

    def selected(self) -> int:
        sel = self.tree.selection()
        return int(sel[0]) if sel else -1

    def row_count(self) -> int:
        return len(self.tree.get_children())

    def _selected(self, _event=None) -> None:
        if self._on_select is not None and self.selected() >= 0:
            self._on_select(self.selected())

    def _opened(self, _event=None) -> None:
        if self._on_open is not None and self.selected() >= 0:
            self._on_open(self.selected())


def sheet_columns(header: dict) -> list[tuple]:
    """シートと同じ表の見出し（2段の見出しを「上の段 / 項目名 [列]」の1段にまとめる）。"""
    columns = []
    tops: list[str] = []
    for cell in header["top"]:
        tops.extend([cell["text"]] * max(1, int(cell.get("span", 1) or 1)))
    for i, name in enumerate(header["names"]):
        top = tops[i] if i < len(tops) else ""
        text = f"{top} / {name}" if top and top != name else str(name)
        columns.append((f"{text} [{header['letters'][i]}]", max(90, min(220, 14 * len(text) + 40)), "w"))
    return columns


class WideTable(ttk.Frame):
    """列の多い表（格納シートと同じ表 107列・ロット履歴 85列）を、軽く見せる。

    Treeview は横に長いと、スクロールのたびに全部の列を描き直すので重い（107列で15列の約10倍）。
    そこで、**決まった列（ロットNO・日時など）＋ 12列ずつ**を見せ、◀ ▶・一覧・「列を探す」で切り替える。
    行の色（tag）は切り替えても残る。
    """

    def __init__(self, master: tk.Misc, *, keep: Sequence[int] = (), per_page: int = 12, height: int = 18,
                 on_select: Optional[Callable[[int], None]] = None) -> None:
        super().__init__(master)
        self.keep = list(keep)
        self.per_page = per_page
        self.header: dict = {"top": [], "names": [], "letters": []}
        self.rows: list = []
        self.tags: Optional[list] = None
        self.pages: list[list[int]] = []
        self.page = 0
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="列").pack(side="left")
        self.prev = ttk.Button(bar, text="◀", width=3, style="Small.TButton", command=lambda: self.show_page(self.page - 1))
        self.prev.pack(side="left", padx=(6, 2))
        self.pick = ttk.Combobox(bar, state="readonly", width=46)
        self.pick.pack(side="left")
        self.pick.bind("<<ComboboxSelected>>", lambda e: self.show_page(self.pick.current()))
        self.next = ttk.Button(bar, text="▶", width=3, style="Small.TButton", command=lambda: self.show_page(self.page + 1))
        self.next.pack(side="left", padx=(2, 12))
        ttk.Label(bar, text="列を探す").pack(side="left")
        self.find_text = tk.StringVar()
        find = ttk.Entry(bar, textvariable=self.find_text, width=14)
        find.pack(side="left", padx=6)
        find.bind("<Return>", lambda e: self.find())
        ttk.Button(bar, text="探す", command=self.find).pack(side="left")
        self.note = ttk.Label(bar, text="", style="Muted.TLabel")
        self.note.pack(side="left", padx=10)
        self.table = Table(self, height=height, on_select=on_select)
        self.table.pack(fill="both", expand=True)
        self.tree = self.table.tree
        self.bind_all_keys()

    def bind_all_keys(self) -> None:
        for widget in (self.tree,):
            widget.bind("<Control-Right>", lambda e: self.show_page(self.page + 1))
            widget.bind("<Control-Left>", lambda e: self.show_page(self.page - 1))

    # -- 中身 -------------------------------------------------------------
    def set_data(self, header: dict, rows: list, tags: Optional[list] = None) -> None:
        self.header, self.rows, self.tags = header, rows, tags
        others = [i for i in range(len(header["names"])) if i not in self.keep]
        self.pages = [others[i:i + self.per_page] for i in range(0, len(others), self.per_page)] or [[]]
        tops = self._tops()
        labels = []
        for cols in self.pages:
            if not cols:
                labels.append("—")
                continue
            letters = header["letters"]
            groups = []
            for c in cols:
                name = tops[c] if c < len(tops) else ""
                if name and name not in groups:
                    groups.append(name)
            text = "・".join(groups[:3]) + ("…" if len(groups) > 3 else "")
            labels.append(f"{letters[cols[0]]}〜{letters[cols[-1]]}  {text}".rstrip())
        self.pick.configure(values=labels)
        self.show_page(min(self.page, len(self.pages) - 1))

    def _tops(self) -> list[str]:
        tops: list[str] = []
        for cell in self.header["top"]:
            tops.extend([cell["text"]] * max(1, int(cell.get("span", 1) or 1)))
        return tops

    def show_page(self, page: int) -> None:
        if not self.pages:
            return
        self.page = max(0, min(page, len(self.pages) - 1))
        cols = self.keep + self.pages[self.page]
        every = sheet_columns(self.header)
        selected = self.table.selected()
        self.table.set_columns([every[c] for c in cols])
        self.table.set_rows([[row[c] if c < len(row) else "" for c in cols] for row in self.rows], self.tags)
        if selected >= 0:
            self.table.select(selected)
        self.pick.current(self.page)
        self.prev.state(["!disabled"] if self.page > 0 else ["disabled"])
        self.next.state(["!disabled"] if self.page < len(self.pages) - 1 else ["disabled"])
        total = len(self.header["names"])
        self.note.configure(text=f"{self.page + 1} / {len(self.pages)}（全部で{total}列。Ctrl+← → でも替わる）")

    def find(self) -> None:
        word = self.find_text.get().strip()
        if not word:
            return
        tops = self._tops()
        names, letters = self.header["names"], self.header["letters"]
        for page, cols in enumerate(self.pages):
            for c in cols:
                text = f"{tops[c] if c < len(tops) else ''} {names[c]} {letters[c]}"
                if word.upper() in text.upper():
                    self.show_page(page)
                    return
        self.note.configure(text=f"「{word}」の列はありません")

    # Table と同じ呼び方
    def selected(self) -> int:
        return self.table.selected()

    def select(self, index: int, *, notify: bool = False) -> None:
        self.table.select(index, notify=notify)

    def row_count(self) -> int:
        return self.table.row_count()


# ------------------------------------------------------------------
# スクロールする枠
# ------------------------------------------------------------------
class ScrollFrame(ttk.Frame):
    def __init__(self, master: tk.Misc, *, background: str = theme.GROUND) -> None:
        super().__init__(master)
        self.canvas = tk.Canvas(self, highlightthickness=0, background=background)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.body = tk.Frame(self.canvas, background=background)
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        for widget in (self.canvas, self.body):
            widget.bind("<Enter>", lambda e: self._wheel(True))
            widget.bind("<Leave>", lambda e: self._wheel(False))

    def _wheel(self, on: bool) -> None:
        if on:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
            self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
            self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))
        else:
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.canvas.unbind_all(seq)

    def _on_wheel(self, event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120) * 3, "units")


# ------------------------------------------------------------------
# 詳細30項目（フォーム ALoad のテキストボックスにあたる）
# ------------------------------------------------------------------
class DetailPanel(ttk.Frame):
    COLUMNS = 4

    def __init__(self, master: tk.Misc, fonts: theme.Fonts, *, empty_text: str) -> None:
        super().__init__(master, style="Card.TFrame", padding=12)
        self.fonts = fonts
        self.empty_text = empty_text
        self.head = ttk.Label(self, text="詳細", style="CardTitle.TLabel")
        self.head.pack(anchor="w")
        self.where = ttk.Label(self, text="", style="CardMuted.TLabel")
        self.where.pack(anchor="w")
        self.note = ttk.Label(self, text="", style="Warn.TLabel")
        self.scroll = ScrollFrame(self, background=theme.SURFACE)
        self.scroll.pack(fill="both", expand=True, pady=(8, 0))
        self.show(None)

    def warn(self, text: str) -> None:
        if text:
            self.note.configure(text=text)
            self.note.pack(anchor="w", fill="x", pady=(6, 0), before=self.scroll)
        else:
            self.note.pack_forget()

    def show(self, row: Optional[dict]) -> None:
        body = self.scroll.body
        for child in body.winfo_children():
            child.destroy()
        self.warn("")
        if not row:
            self.where.configure(text="")
            tk.Label(body, text=self.empty_text, background=theme.SURFACE, foreground=theme.MUTED,
                     font=self.fonts.body, wraplength=420, justify="left").pack(anchor="w", pady=8)
            return
        pack = f"・ロットの{row['pack']}/{row['packs']}行目" if row.get("packs", 1) > 1 else ""
        self.where.configure(text=f"{row['date']} {row['time']}{pack}・{row['file']} の {row['row']} 行目")
        for group in row["detail"]:
            tk.Label(body, text=group["group"], background=theme.SURFACE, foreground=theme.MUTED,
                     font=self.fonts.small).pack(anchor="w", pady=(10, 2))
            grid = tk.Frame(body, background=theme.SURFACE)
            grid.pack(fill="x")
            for i, f in enumerate(group["fields"]):
                cell = tk.Frame(grid, background=theme.SURFACE, highlightbackground=theme.RULE,
                                highlightthickness=1, padx=6, pady=3)
                cell.grid(row=i // self.COLUMNS, column=i % self.COLUMNS, sticky="nsew", padx=2, pady=2)
                tk.Label(cell, text=f["label"], background=theme.SURFACE, foreground=theme.MUTED,
                         font=self.fonts.small, anchor="w").pack(fill="x")
                tk.Label(cell, text=f["value"] or "—", background=theme.SURFACE,
                         foreground=theme.INK if f["value"] else theme.MUTED,
                         font=self.fonts.value, anchor="w").pack(fill="x")
            for c in range(self.COLUMNS):
                grid.columnconfigure(c, weight=1, uniform="detail")


def labeled_value(master: tk.Misc, row: int, label: str, value: str, *, style_prefix: str = "") -> ttk.Label:
    ttk.Label(master, text=label, style=f"{style_prefix}Muted.TLabel" if style_prefix else "Muted.TLabel") \
        .grid(row=row, column=0, sticky="nw", padx=(0, 12), pady=2)
    out = ttk.Label(master, text=value, style=f"{style_prefix}.TLabel" if style_prefix else "TLabel",
                    wraplength=760, justify="left")
    out.grid(row=row, column=1, sticky="nw", pady=2)
    return out


def center_over(top: tk.Toplevel, parent: tk.Misc) -> None:
    """小さな窓を、親の窓の真ん中に出す。"""
    top.update_idletasks()
    width, height = top.winfo_reqwidth(), top.winfo_reqheight()
    x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
    y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 3)
    top.geometry(f"+{x}+{y}")
