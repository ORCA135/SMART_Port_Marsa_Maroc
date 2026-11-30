"""Smart Port Digital Twin: local desktop launcher (Tkinter).

Starts the platform on this computer only and opens it in the browser:

* applies the database migrations (idempotent), then runs ONE uvicorn process on 127.0.0.1;
* that process serves both the API (/api/v1) and the built React interface (FRONTEND_DIST), so
  there is one local address and no CORS or proxy setup;
* uses the project's own configuration (.env; by default the SQLite file data/dev.db), so the
  data you see is your local development data. No other database is touched.

Run:     double-click "Smart Port Digital Twin.bat"
         (= .venv\\Scripts\\pythonw.exe launcher\\smart_port_launcher.py)
Check:   .venv\\Scripts\\python.exe launcher\\smart_port_launcher.py --check   (headless self-test)

Only the Python standard library is used here (tkinter, subprocess, urllib).
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
DIST = FRONTEND / "dist"
HOST = "127.0.0.1"  # never exposed to the network
DEFAULT_PORT = 8765  # away from the usual development ports (8000, 5173)
WIN = os.name == "nt"

NAVY, NAVY_2, TEAL, INK, MUTED, SURFACE = (
    "#0a1d30",
    "#163a5c",
    "#0b7a75",
    "#0e1c2b",
    "#5e6e7e",
    "#edf1f4",
)
OK, WARN, DANGER, IDLE = "#1f7a4d", "#a15c00", "#b42318", "#8796a5"


# ----------------------------------------------------------------------------- helpers
def python_exe() -> str:
    """The console interpreter next to the running one (pythonw has no usable stdout)."""
    exe = Path(sys.executable)
    candidate = exe.with_name("python.exe") if WIN else exe
    return str(candidate if candidate.exists() else exe)


def find_free_port(start: int = DEFAULT_PORT, attempts: int = 50) -> int:
    for port in range(start, start + attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"no free local port between {start} and {start + attempts - 1}")


def base_url(port: int) -> str:
    return f"http://{HOST}:{port}"


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(FRONTEND_DIST=str(DIST), PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    return env


def migrate_cmd() -> list[str]:
    return [python_exe(), "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"]


def server_cmd(port: int) -> list[str]:
    return [python_exe(), "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", str(port)]


def demo_cmd(port: int) -> list[str]:
    return [python_exe(), "scripts/demo.py", "--api", f"{base_url(port)}/api/v1"]


def build_cmd() -> list[str]:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        raise RuntimeError(
            "Node.js / npm is not installed: it is only needed to build the interface"
        )
    return [npm, "run", "build"]


def health(port: int, timeout: float = 2.0) -> dict | None:
    try:
        with urllib.request.urlopen(f"{base_url(port)}/api/v1/health", timeout=timeout) as r:
            return json.loads(r.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None


def interface_status() -> tuple[bool, str]:
    index = DIST / "index.html"
    if not index.is_file():
        return False, "not built yet"
    built = datetime.fromtimestamp(index.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    return True, f"built {built}"


def database_label() -> str:
    """Which database the local configuration points to (never prints credentials)."""
    try:
        sys.path.insert(0, str(ROOT / "backend"))
        from app.core.config import Settings

        cwd = os.getcwd()
        os.chdir(ROOT)  # .env and relative SQLite paths are resolved from the project root
        try:
            s = Settings()
        finally:
            os.chdir(cwd)
        if s.database_backend == "sqlite":
            return f"SQLite {s.database_url.split('///', 1)[-1]}"
        return f"{s.database_backend} (from .env)"
    except Exception:  # noqa: BLE001 - informative only
        return "from .env"


class Proc:
    """A child process whose output lines are pushed to a queue (read by the UI thread)."""

    def __init__(self, name: str, cmd: list[str], cwd: Path, out: queue.Queue[tuple[str, str]]):
        flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if WIN else 0
        self.name = name
        self.proc = subprocess.Popen(
            cmd, cwd=cwd, env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
            creationflags=flags, start_new_session=not WIN,
        )  # fmt: skip
        threading.Thread(target=self._pump, args=(out,), daemon=True).start()

    def _pump(self, out: queue.Queue[tuple[str, str]]) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            out.put((self.name, line.rstrip()))
        out.put((self.name, f"[exited with code {self.proc.wait()}]"))

    def running(self) -> bool:
        return self.proc.poll() is None

    def stop(self, grace_s: float = 8.0) -> None:
        if not self.running():
            return
        try:  # graceful first (uvicorn finishes the requests in progress)
            self.proc.send_signal(signal.CTRL_BREAK_EVENT if WIN else signal.SIGINT)
            self.proc.wait(timeout=grace_s)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            self.proc.kill()
            self.proc.wait(timeout=5)


# ----------------------------------------------------------------------------- UI
class Launcher(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Smart Port Digital Twin")
        self.geometry("860x600")
        self.minsize(720, 480)
        self.configure(bg=SURFACE)
        self.out: queue.Queue[tuple[str, str]] = queue.Queue()
        self.server: Proc | None = None
        self.task: Proc | None = None  # build or demo
        self.port: int | None = None
        self.opened = False
        self.ready = False
        self._style()
        self._layout()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._drain)
        self.after(1000, self._poll)
        self._refresh()
        self.log("launcher", f"project: {ROOT}")
        self.log("launcher", f"database: {database_label()}")

    # -- look
    def _style(self) -> None:
        st = ttk.Style(self)
        st.theme_use("clam")
        base = ("Segoe UI", 10)
        st.configure(".", font=base, background=SURFACE, foreground=INK)
        st.configure("Card.TFrame", background="white")
        st.configure("Card.TLabel", background="white", foreground=INK)
        st.configure("Muted.TLabel", background="white", foreground=MUTED)
        st.configure("TButton", padding=(14, 7), font=("Segoe UI Semibold", 10))
        st.configure("Primary.TButton", background=NAVY_2, foreground="white", bordercolor=NAVY_2)
        st.map("Primary.TButton", background=[("disabled", "#8ea4bb"), ("active", NAVY)],
               foreground=[("disabled", "#f1f5f9")])  # fmt: skip
        st.configure("Accent.TButton", background=TEAL, foreground="white", bordercolor=TEAL)
        st.map("Accent.TButton", background=[("disabled", "#8ea4bb"), ("active", "#08625e")],
               foreground=[("disabled", "#f1f5f9")])  # fmt: skip

    def _layout(self) -> None:
        head = tk.Frame(self, bg=NAVY, padx=20, pady=14)
        head.pack(fill="x")
        tk.Label(head, text="Smart Port Digital Twin", bg=NAVY, fg="white",
                 font=("Segoe UI Semibold", 16)).pack(anchor="w")  # fmt: skip
        tk.Label(head, text="Local launcher · synthetic terminal data · runs only on this computer",
                 bg=NAVY, fg="#bccbda", font=("Segoe UI", 10)).pack(anchor="w")  # fmt: skip
        tk.Frame(self, bg=TEAL, height=3).pack(fill="x")

        card = ttk.Frame(self, style="Card.TFrame", padding=16)
        card.pack(fill="x", padx=16, pady=(14, 8))
        self.lights: dict[str, tuple[tk.Canvas, ttk.Label]] = {}
        for row, key in enumerate(("Server", "Database", "Interface")):
            dot = tk.Canvas(card, width=14, height=14, bg="white", highlightthickness=0)
            dot.grid(row=row, column=0, padx=(0, 8), pady=3)
            ttk.Label(card, text=key, style="Card.TLabel", width=10).grid(
                row=row, column=1, sticky="w"
            )
            value = ttk.Label(card, text="—", style="Muted.TLabel")
            value.grid(row=row, column=2, sticky="w")
            self.lights[key] = (dot, value)
        self.url = ttk.Label(card, text="", style="Card.TLabel", foreground=TEAL, cursor="hand2",
                             font=("Segoe UI Semibold", 10, "underline"))  # fmt: skip
        self.url.grid(row=0, column=3, sticky="e", padx=(24, 0))
        self.url.bind("<Button-1>", lambda _e: self.open_browser())
        card.columnconfigure(2, weight=1)

        bar = ttk.Frame(self, padding=(16, 0))
        bar.pack(fill="x")
        self.b_start = ttk.Button(bar, text="▶  Start", style="Accent.TButton", command=self.start)
        self.b_stop = ttk.Button(bar, text="■  Stop", command=self.stop)
        self.b_open = ttk.Button(
            bar, text="Open in browser", style="Primary.TButton", command=self.open_browser
        )
        self.b_build = ttk.Button(bar, text="Build interface", command=self.build)
        self.b_demo = ttk.Button(bar, text="Load demo data", command=self.demo)
        for b in (self.b_start, self.b_stop, self.b_open, self.b_build, self.b_demo):
            b.pack(side="left", padx=(0, 8))

        logf = ttk.Frame(self, padding=(16, 10, 16, 16))
        logf.pack(fill="both", expand=True)
        self.text = tk.Text(logf, height=12, wrap="none", bg="#0f2840", fg="#dee6ef",
                            insertbackground="white", font=("Cascadia Mono", 9), relief="flat",
                            padx=10, pady=8)  # fmt: skip
        scroll = ttk.Scrollbar(logf, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set, state="disabled")
        scroll.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)

    # -- state
    def _light(self, key: str, colour: str, text: str) -> None:
        dot, label = self.lights[key]
        dot.delete("all")
        dot.create_oval(2, 2, 12, 12, fill=colour, outline=colour)
        label.configure(text=text)

    def _refresh(self) -> None:
        running = self.server is not None and self.server.running()
        busy = self.task is not None and self.task.running()
        built, info = interface_status()
        self._light("Interface", OK if built else WARN, info)
        if not running:
            self._light("Server", IDLE, "stopped")
            self._light("Database", IDLE, "—")
            self.url.configure(text="")
        self.b_start.state(["disabled"] if running or busy else ["!disabled"])
        self.b_stop.state(["!disabled"] if running else ["disabled"])
        self.b_open.state(["!disabled"] if running and self.ready else ["disabled"])
        self.b_build.state(["disabled"] if busy or running else ["!disabled"])
        self.b_demo.state(["!disabled"] if running and self.ready and not busy else ["disabled"])

    def log(self, source: str, line: str) -> None:
        self.text.configure(state="normal")
        self.text.insert("end", f"{datetime.now():%H:%M:%S}  {source:<9} {line}\n")
        if int(self.text.index("end-1c").split(".")[0]) > 3000:
            self.text.delete("1.0", "500.0")
        self.text.see("end")
        self.text.configure(state="disabled")

    def _drain(self) -> None:
        try:
            while True:
                self.log(*self.out.get_nowait())
        except queue.Empty:
            pass
        self.after(150, self._drain)

    def _poll(self) -> None:
        if self.server is not None and self.server.running() and self.port:
            port = self.port
            threading.Thread(target=self._check_health, args=(port,), daemon=True).start()
        self._refresh()
        self.after(2000, self._poll)

    def _check_health(self, port: int) -> None:
        h = health(port)
        self.after(0, self._show_health, h)

    def _show_health(self, h: dict | None) -> None:
        if self.server is None or not self.server.running():
            return
        if h is None:
            self._light("Server", WARN, "starting…")
            return
        db = h.get("components", {}).get("database", {})
        self._light("Server", OK, f"running on {base_url(self.port or 0)}")
        up = db.get("status") == "up"
        self._light("Database", OK if up else DANGER, db.get("detail") or db.get("status", "?"))
        self.url.configure(text=f"{base_url(self.port or 0)}  ↗")
        if not self.ready:
            self.ready = True
            self._refresh()
            if not self.opened:
                self.opened = True
                self.open_browser()

    # -- actions
    def start(self) -> None:
        if not interface_status()[0]:
            if messagebox.askyesno(
                "Interface not built",
                "The web interface has not been built yet.\n\n"
                "Build it now? (needs Node.js, about 1 minute)",
            ):
                self.build(then_start=True)
            return
        self.port = find_free_port()
        self.ready, self.opened = False, False
        self._light("Server", WARN, "applying database migrations…")
        self.b_start.state(["disabled"])
        threading.Thread(target=self._migrate_then_serve, daemon=True).start()

    def _migrate_then_serve(self) -> None:
        self.out.put(("launcher", "applying database migrations (alembic upgrade head)"))
        mig = Proc("migrate", migrate_cmd(), ROOT, self.out)
        code = mig.proc.wait()
        if code != 0:
            self.out.put(
                ("launcher", "migrations failed: the server was not started (see the log above)")
            )
            self.after(0, self._refresh)
            return
        assert self.port is not None
        self.out.put(("launcher", f"starting the server on {base_url(self.port)}"))
        self.server = Proc("server", server_cmd(self.port), ROOT, self.out)

    def stop(self) -> None:
        if self.server is not None:
            self._light("Server", WARN, "stopping…")
            server = self.server
            threading.Thread(
                target=lambda: (server.stop(), self.after(0, self._refresh)), daemon=True
            ).start()
            self.ready = False

    def open_browser(self) -> None:
        if self.port and self.ready:
            webbrowser.open(base_url(self.port) + "/")

    def build(self, then_start: bool = False) -> None:
        try:
            cmd = build_cmd()
        except RuntimeError as exc:
            messagebox.showerror("Cannot build the interface", str(exc))
            return
        self.log("launcher", "building the web interface (npm run build)")
        self.task = Proc("build", cmd, FRONTEND, self.out)

        def wait() -> None:
            ok = self.task is not None and self.task.proc.wait() == 0
            self.after(0, self._refresh)
            if ok and then_start:
                self.after(0, self.start)

        threading.Thread(target=wait, daemon=True).start()
        self._refresh()

    def demo(self) -> None:
        if not self.port:
            return
        question = (
            "Create the three demo datasets (demo-normal-42, demo-peak-7, demo-disruption-3) "
            "with plans, 45 simulation runs and trained models?\n\nAbout 1–2 minutes. It "
            "refuses to run if the demo datasets already exist; nothing is deleted."
        )
        if not messagebox.askyesno("Load demo data", question):
            return
        self.task = Proc("demo", demo_cmd(self.port), ROOT, self.out)
        self._refresh()

    def on_close(self) -> None:
        running = self.server is not None and self.server.running()
        if running and not messagebox.askyesno("Quit", "Stop the Smart Port server and quit?"):
            return
        for p in (self.task, self.server):
            if p is not None:
                p.stop()
        self.destroy()


# ----------------------------------------------------------------------------- self-test
def self_check() -> int:
    """Headless check: migrate, start, verify the interface and the API, stop."""
    ok_built, info = interface_status()
    print(f"interface: {info}")
    if not ok_built:
        print("FAIL: build the interface first (npm run build in frontend/)")
        return 1
    out: queue.Queue[tuple[str, str]] = queue.Queue()
    port = find_free_port()
    if (
        subprocess.run(migrate_cmd(), cwd=ROOT, env=child_env(), capture_output=True).returncode
        != 0
    ):
        print("FAIL: migrations")
        return 1
    server = Proc("server", server_cmd(port), ROOT, out)
    try:
        deadline = time.monotonic() + 90
        h = None
        while time.monotonic() < deadline and server.running() and (h := health(port)) is None:
            time.sleep(0.5)
        if h is None:
            print("FAIL: server did not become healthy")
            return 1
        with urllib.request.urlopen(base_url(port) + "/digital-twin", timeout=5) as r:
            page = r.read().decode("utf-8", "replace")
        db_status = h["components"]["database"]["status"]
        print(f"server: {base_url(port)}  health: {h['status']}  database: {db_status}")
        print(f"interface served at a deep link: {'<div id="root">' in page}")
        return 0 if h["status"] == "ok" and '<div id="root">' in page else 1
    finally:
        server.stop()
        print("server stopped")


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(self_check())
    Launcher().mainloop()
