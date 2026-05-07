"""
ui/update_popup.py
Popup de atualização não-intrusivo — aparece no canto inferior direito,
não bloqueia o app, permite baixar em background.
"""
import threading
import tkinter as tk
from tkinter import ttk


BG   = "#050c18"
BG2  = "#0a1428"
CYAN = "#00d4ff"
DIM  = "#1e3a4a"
RED  = "#ff2d6b"
WARN = "#ff8800"
GREEN = "#00d4ff"


def show_update_popup(root: tk.Tk, sha: str, message: str,
                      count: int, on_apply=None, on_dismiss=None):
    """
    Exibe popup de atualização no canto inferior direito da janela root.
    Não usa grab_set() — não bloqueia o app.
    on_apply() → chamado quando usuário clica em Atualizar.
    on_dismiss() → chamado quando usuário descarta.
    """
    popup = tk.Toplevel(root)
    popup.overrideredirect(True)         # sem barra de título
    popup.attributes("-topmost", True)
    popup.configure(bg=CYAN)            # borda cyan

    inner = tk.Frame(popup, bg=BG2, padx=16, pady=12)
    inner.pack(padx=1, pady=1)

    # Título
    title_f = tk.Frame(inner, bg=BG2)
    title_f.pack(fill="x")
    tk.Label(title_f, text="⬆  ATUALIZAÇÃO DISPONÍVEL",
             bg=BG2, fg=CYAN, font=("Consolas", 9, "bold")).pack(side="left")
    tk.Button(title_f, text="✕", bg=BG2, fg=DIM, relief="flat",
              font=("Consolas", 8),
              command=lambda: _dismiss()).pack(side="right")

    # Info
    n_txt = f"{count} commit{'s' if count != 1 else ''} novo{'s' if count != 1 else ''}"
    tk.Label(inner, text=n_txt, bg=BG2, fg=WARN,
             font=("Consolas", 8)).pack(anchor="w", pady=(4, 0))
    tk.Label(inner, text=message[:55] + ("…" if len(message) > 55 else ""),
             bg=BG2, fg="#a0c8d8", font=("Consolas", 8)).pack(anchor="w")
    tk.Label(inner, text=f"#{sha[:8]}",
             bg=BG2, fg=DIM, font=("Consolas", 7)).pack(anchor="w")

    # Barra de progresso (oculta até clicar)
    progress_var = tk.StringVar(value="")
    prog_lbl = tk.Label(inner, textvariable=progress_var,
                        bg=BG2, fg=CYAN, font=("Consolas", 7),
                        wraplength=280, justify="left")

    bar = ttk.Progressbar(inner, mode="indeterminate", length=280)

    # Botões
    btn_f = tk.Frame(inner, bg=BG2)
    btn_f.pack(fill="x", pady=(10, 0))

    update_btn = tk.Button(
        btn_f, text="⬇ Atualizar agora",
        bg=CYAN, fg=BG, font=("Consolas", 8, "bold"),
        relief="flat", padx=10,
        command=lambda: _start_update()
    )
    update_btn.pack(side="left")

    tk.Button(btn_f, text="Depois",
              bg=BG2, fg=DIM, relief="flat",
              font=("Consolas", 8), padx=8,
              command=lambda: _dismiss()).pack(side="left", padx=6)

    restart_btn = tk.Button(
        btn_f, text="🔄 Reiniciar",
        bg=BG2, fg=WARN, relief="flat",
        font=("Consolas", 8), padx=8,
        command=lambda: _restart()
    )

    def _position():
        root.update_idletasks()
        popup.update_idletasks()
        rw = root.winfo_x() + root.winfo_width()
        rh = root.winfo_y() + root.winfo_height()
        pw = popup.winfo_width()
        ph = popup.winfo_height()
        x  = rw - pw - 16
        y  = rh - ph - 48
        popup.geometry(f"+{x}+{y}")

    def _dismiss():
        popup.destroy()
        if on_dismiss:
            on_dismiss()

    def _start_update():
        update_btn.config(state="disabled", text="⏳ Baixando...")
        progress_var.set("")
        prog_lbl.pack(anchor="w", pady=(4, 0))
        bar.pack(fill="x", pady=(2, 0))
        bar.start(12)
        _position()

        def _run():
            from services.updater import apply_update
            lines = []
            def _prog(line):
                lines.append(line)
                root.after(0, lambda l=line: progress_var.set(l))

            ok, msg = apply_update(on_progress=_prog)

            def _done():
                bar.stop()
                bar.pack_forget()
                if ok:
                    prog_lbl.config(fg=CYAN)
                    progress_var.set("✓ " + msg[:60])
                    update_btn.config(text="✓ Atualizado!")
                    restart_btn.pack(side="left", padx=4)
                else:
                    prog_lbl.config(fg=RED)
                    progress_var.set("✗ " + msg[:60])
                    update_btn.config(state="normal", text="⬇ Tentar novamente")
                _position()
                if on_apply:
                    on_apply(ok, msg)

            root.after(0, _done)

        threading.Thread(target=_run, daemon=True).start()

    def _restart():
        import sys, subprocess
        popup.destroy()
        subprocess.Popen([sys.executable] + sys.argv)
        root.after(500, root.destroy)

    # Posiciona após render
    root.after(100, _position)
    # Auto-fecha em 60s se não interagir
    popup.after(60000, lambda: popup.destroy() if popup.winfo_exists() else None)
    return popup