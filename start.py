"""
start.py — Punto de entrada del sistema SoyLeo AI.
Abre el dashboard en Chrome y levanta el servidor FastAPI.

Uso:
    python start.py
"""

import sys
import webbrowser
import uvicorn

URL = "http://localhost:8000"


def main():
    print("\n" + "═" * 45)
    print("  SoyLeo AI — Sistema SDR")
    print("═" * 45)
    print(f"  Dashboard: {URL}")
    print("  Ctrl+C para detener\n")

    webbrowser.open(URL)
    uvicorn.run("main:app", host="localhost", port=8000, reload=True)


if __name__ == "__main__":
    main()
