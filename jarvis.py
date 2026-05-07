"""
jarvis.py — JARVIS assistente pessoal (separado do painel cyber).
Execute: python jarvis.py
"""
import logging
import tkinter as tk
from ui.jarvis_window import JarvisApp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

if __name__ == "__main__":
    root = tk.Tk()
    app  = JarvisApp(root)
    root.mainloop()