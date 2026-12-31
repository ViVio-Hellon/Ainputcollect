"""tkinter の窓に出ている言葉を、場面ごとに書き出す（画面の見本）。 python make_ui_golden.py <出力先> <写真の置き場>"""
import datetime as dt, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT))
OUT = Path(sys.argv[1]).resolve(); SHOTS = Path(sys.argv[2]); SHOTS.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="ui"))
os.environ.update({"AINPUT_LOCAL_DIR": f"{TMP}/local", "AINPUT_EXPORT_DIR": f"{TMP}/export", "AINPUT_MASTER_DIR": f"{TMP}/master",
                   "AINPUT_SHARED_DIR": f"{TMP}/shared", "AINPUT_LOG_DIR": f"{TMP}/logs", "AINPUT_QUIET": "1",
                   "COMPUTERNAME": "PC-TEST", "AINPUT_SOURCE_DIR": str(OUT / "fixtures" / "terminals")})
sys.dont_write_bytecode = True
import tkinter as tk
from tkinter import messagebox, ttk
class FakeDate(dt.date):
    @classmethod
    def today(cls): return cls(2024, 7, 20)
import desktop.tab_import, desktop.calendar_picker
desktop.tab_import.date = FakeDate; desktop.calendar_picker.date = FakeDate
said = []
for n in ("showinfo", "showwarning", "showerror"):
    setattr(messagebox, n, lambda title, msg, _n=n, **kw: said.append([_n, title, msg]))
messagebox.askyesno = lambda title, msg, **kw: (said.append(["askyesno", title, msg]), True)[1]
import app
(TMP / "master").mkdir(); shutil.copy(ROOT / "config" / "端末IDマスタ.csv", TMP / "master")
app.connect_event_log()
from app import actions
from app_core import app_config, jobs, ops
from desktop import theme
from desktop.window import MainWindow
actions.print_opener = lambda p: None
root = tk.Tk(); root.geometry("1280x820+0+0")
w = MainWindow(root, theme.apply(root), on_close=lambda r: None)
STEPS = []
def pump(sec=0.5):
    end = time.time() + sec
    while time.time() < end: root.update(); time.sleep(0.02)
def norm(t):
    t = str(t).replace(str(OUT / "fixtures" / "terminals"), "<元>").replace(str(TMP), "<TMP>").replace(app_config.version(), "<版>")
    t = re.sub(r"[EROIWC]\d{4}-\d{4}-[0-9A-Z]{3}", "<番号>", t)
    t = re.sub(r"取込 \d{4}/\d\d/\d\d \d\d:\d\d", "取込 <時刻>", t)
    t = re.sub(r"_\d{8}-\d{6}(_\d+)?\.(csv|html)", r"_STAMP.\2", t)
    return t
def texts(widget, out):
    if widget.winfo_manager() == "" and not isinstance(widget, (tk.Tk, tk.Toplevel)): return
    c = widget.winfo_class()
    if c in ("TLabel", "Label", "TButton", "TRadiobutton", "TLabelframe"):
        t = widget.cget("text")
        if str(t): out.append(["button" if c == "TButton" else "text", norm(t), "disabled" if c == "TButton" and widget.instate(["disabled"]) else ""])
    if c in ("TEntry",): out.append(["entry", norm(widget.get()), ""])
    if c == "TCombobox": out.append(["combo", norm(widget.get()), [norm(v) for v in widget.cget("values")]])
    if c == "Text": out.append(["textarea", norm(widget.get("1.0", "end").strip()), ""])
    if c == "Treeview":
        cols = widget["columns"]
        out.append(["table", [norm(widget.heading(x, "text")) for x in cols],
                    [[norm(v) for v in (str(widget.set(i, x)) for x in cols)] for i in widget.get_children()]])
        return
    if c == "TNotebook":
        out.append(["tabs", [norm(widget.tab(t, "text")) for t in widget.tabs()], ""])
        texts(root.nametowidget(widget.select()), out); return
    for child in widget.winfo_children():
        if isinstance(child, tk.Toplevel): continue
        texts(child, out)
def shot(name): subprocess.run(["import", "-window", "root", str(SHOTS / f"{name}.png")], check=False)
def step(name, top=None, photo=True):
    pump(0.4); out = []; texts(top or root, out)
    STEPS.append({"step": name, "texts": out, "said": [[a, b, norm(c)] for a, b, c in said]}); said.clear()
    if photo: shot(name)
TABS = [("import", w.tab_import), ("terminals", w.tab_terminals), ("cancels", w.tab_cancels), ("reasoned", w.tab_reasoned),
        ("sheet", w.tab_sheet), ("lot", w.tab_lot), ("settings", w.tab_settings)]
def tops(): return [c for c in root.winfo_children() if isinstance(c, tk.Toplevel)]
def each(prefix):
    for n, t in TABS: w.show_tab(t); step(f"{prefix}_{n}")
pump(1.0); each("before")
w.show_tab(w.tab_import); w.tab_import.start("2024/07/01", ""); step("refused_import")
w.tab_import.quick("last_month"); step("quick_last_month")
w.tab_import.start("2024/07/01", "2024/07/03")
while jobs.get_registry().running() or w.tab_import._watching: pump(0.1)
each("loaded")
w.show_tab(w.tab_import); w.tab_import.end_field.open(); step("calendar", tops()[0]); w.tab_import.end_field.popup.close()
w.show_tab(w.tab_cancels); w.tab_cancels.table.select(0, notify=True); step("cancel_detail")
w.tab_cancels.find("ZZZ9"); step("cancel_missing")
w.tab_cancels.open_sheet(); step("sheet_window", tops()[0]); w.tab_cancels.sheet_table.show_page(4); step("sheet_window_page5", tops()[0]); tops()[0].destroy()
w.tab_cancels.table.select(0, notify=True); w.tab_cancels.print_dialog(); step("print_dialog", tops()[0]); tops()[0].destroy()
w.tab_cancels.export(); step("cancel_csv")
w.show_tab(w.tab_terminals); w.tab_terminals.export_split("cancels"); step("split_csv")
w.show_tab(w.tab_lot); w.tab_lot.search("a000001"); step("lot_found"); w.tab_lot.search("NOTHING1"); step("lot_missing")
w.tab_lot.search("A000001")
w.set_terminal("HH"); each("filtered")
w.set_terminal("（空白）"); w.show_tab(w.tab_cancels); step("filtered_empty_cancels"); w.show_tab(w.tab_lot); step("filtered_empty_lot")
w.set_terminal(""); w.tab_settings.show_master(); pump(1.0); step("master")
p = w.tab_settings.master_page; p.table.select(0, notify=True); p.name_var.set("L-9"); p.put(); step("master_dirty"); p.id_var.set("hh"); p.name_var.set("新しい"); p.put(); step("master_added")
p.save(); pump(1.5); step("master_saved")
w.tab_settings.sub.select(0); w.tab_settings.check(); pump(1.0); step("settings_checked")
w.tab_settings.vars["export_dir"].set("相対"); w.tab_settings.save(); pump(1.0); step("settings_refused")
w.tab_settings.vars["export_dir"].set(""); w.tab_settings.save(); pump(1.0); step("settings_saved")
ok, failure = w.do("試しの操作", lambda: 1 / 0); step("error_dialog", tops()[0]); [t.destroy() for t in tops()]
w.show_tab(w.tab_logs); pump(1.5); step("logs")
w.goto_log(failure.event_id); pump(1.0); step("why_sheet", tops()[0])
(OUT / "ui_texts.json").write_text("[\n" + ",\n".join(json.dumps(s, ensure_ascii=False) for s in STEPS) + "\n]\n", encoding="utf-8")
print(len(STEPS), "場面"); root.destroy()
