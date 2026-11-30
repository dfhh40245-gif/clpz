import os, sys, urllib.request, subprocess, threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

URL = "https://github.com/dfhh40245-gif/clpz/releases/download/v1.0.7/CLPZ.exe"
INSTALL_DIR = Path(os.environ["USERPROFILE"]) / "Desktop" / "CLPZ"
EXE_PATH = INSTALL_DIR / "CLPZ.exe"

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CLPZ Setup")
        self.geometry("420x180")
        self.resizable(False, False)
        tk.Label(self, text="Installing CLPZ", font=("Segoe UI", 14, "bold")).pack(pady=10)
        self.status = tk.Label(self, text="Preparing...", font=("Segoe UI", 10))
        self.status.pack()
        self.progress = ttk.Progressbar(self, length=360, mode="determinate")
        self.progress.pack(pady=10)
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            INSTALL_DIR.mkdir(parents=True, exist_ok=True)
            self.status.config(text="Downloading CLPZ...")
            def hook(count, block, total):
                if total > 0:
                    pct = min(100, count * block * 100 // total)
                    self.progress["value"] = pct
                    self.update_idletasks()
            urllib.request.urlretrieve(URL, EXE_PATH, hook)
            self.progress["value"] = 100
            self.status.config(text="Creating shortcut...")
            base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
            ico = base / "clpz.ico"
            icon_path = EXE_PATH
            if ico.exists():
                target_ico = INSTALL_DIR / "clpz.ico"
                target_ico.write_bytes(ico.read_bytes())
                icon_path = target_ico
            ps = (
                "$ws=New-Object -ComObject WScript.Shell;"
                "$sc=$ws.CreateShortcut(\"$env:USERPROFILE\\Desktop\\CLPZ.lnk\");"
                "$sc.TargetPath=\"%s\";" % str(EXE_PATH) +
                "$sc.WorkingDirectory=\"%s\";" % str(INSTALL_DIR) +
                "$sc.IconLocation=\"%s\";" % str(icon_path) +
                "$sc.Save()"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False)
            self.status.config(text="Done. Launching CLPZ...")
            subprocess.Popen([str(EXE_PATH)], cwd=str(INSTALL_DIR))
            self.after(1500, self.destroy)
        except Exception as e:
            messagebox.showerror("CLPZ Setup", str(e))
            self.destroy()

if __name__ == "__main__":
    App().mainloop()
