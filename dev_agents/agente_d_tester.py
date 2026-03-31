"""
agente_d_tester.py
Agente de diagnóstico del sistema SoyLeo AI.
Verifica que cada componente funciona antes de usar el sistema.

Uso:
    python dev_agents/agente_d_tester.py
"""

import os
import sys
import time
import asyncio
import importlib
import importlib.util
from pathlib import Path

# Agregar el root al path
ROOT = Path(__file__).parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv()

# ── Colores ANSI ──────────────────────────────────────────────
RESET   = "\033[0m"
BOLD    = "\033[1m"
GREEN   = "\033[92m"
RED     = "\033[91m"
YELLOW  = "\033[93m"
CYAN    = "\033[96m"
WHITE   = "\033[97m"
DIM     = "\033[2m"

OK      = f"{GREEN}✓{RESET}"
FAIL    = f"{RED}✗{RESET}"
SKIP    = f"{YELLOW}○{RESET}"


# ── Archivos críticos que deben existir ──────────────────────
CRITICAL_FILES = [
    "main.py",
    "requirements.txt",
    "SERVICE_PROFILE.md",
    ".env",
    "agents/__init__.py",
    "agents/base_agent.py",
    "core/__init__.py",
    "core/models.py",
    "core/state_manager.py",
    "core/websocket_manager.py",
    "core/database.py",
    "skills/_template.md",
    "skills/skill_google_search.md",
    "dev_agents/agente_a_skills.py",
    "dev_agents/agente_b_scripts.py",
    "dev_agents/agente_c_interlocutor.py",
    "dev_agents/agente_d_tester.py",
]

# Agentes de producción a verificar (los que existan)
PRODUCTION_AGENTS = [
    "agents.base_agent",
]


# ── Helpers de formato ────────────────────────────────────────
def header():
    w = 45
    print(f"\n{BOLD}{WHITE}{'═' * w}{RESET}")
    print(f"{BOLD}{WHITE}  SoyLeo AI — Diagnóstico del Sistema{RESET}")
    print(f"{BOLD}{WHITE}{'═' * w}{RESET}\n")


def result_line(icon: str, label: str, detail: str = ""):
    detail_str = f"{DIM}  — {detail}{RESET}" if detail else ""
    print(f"  {icon} {label}{detail_str}")


def footer(passed: int, total: int):
    w = 45
    print(f"\n{BOLD}{WHITE}{'═' * w}{RESET}")
    color = GREEN if passed == total else (YELLOW if passed >= total // 2 else RED)
    print(f"  {color}{BOLD}{passed}/{total}{RESET} componentes operativos")
    print(f"{BOLD}{WHITE}{'═' * w}{RESET}\n")


# ── Checks ────────────────────────────────────────────────────

def check_file_structure() -> tuple[bool, str]:
    """Verifica que existan todos los archivos críticos."""
    missing = []
    for f in CRITICAL_FILES:
        if not (ROOT / f).exists():
            missing.append(f)
    if missing:
        return False, f"Faltan: {', '.join(missing[:3])}{'...' if len(missing) > 3 else ''}"
    return True, f"{len(CRITICAL_FILES)} archivos presentes"


def check_python_imports() -> tuple[bool, str]:
    """Verifica que los agentes Python se puedan importar sin error."""
    # Descubrir todos los .py en agents/ dinámicamente
    agents_dir = ROOT / "agents"
    py_files = [f for f in agents_dir.glob("*.py") if f.name != "__init__.py"]

    if not py_files:
        return False, "No se encontraron agentes .py"

    errors = []
    for py_file in py_files:
        module_name = f"agents.{py_file.stem}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, py_file)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception as e:
            errors.append(f"{py_file.name}: {type(e).__name__}")

    if errors:
        return False, f"Errores en: {', '.join(errors)}"
    return True, f"{len(py_files)} módulo(s) importados OK"


async def check_groq_api() -> tuple[bool, str]:
    """Realiza un llamado mínimo a Groq para verificar que la API funciona (motor principal)."""
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return False, "GROQ_API_KEY no está configurada en .env"

    try:
        from groq import Groq
        client = Groq(api_key=api_key)

        t0 = time.perf_counter()
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": "responde solo la palabra 'ok' en minúsculas"}],
            max_tokens=10,
        )
        latency = time.perf_counter() - t0

        text = response.choices[0].message.content.strip().lower()
        if "ok" in text:
            return True, f"llama-3.1-8b-instant — latencia: {latency:.1f}s"
        else:
            return False, f"Respuesta inesperada: '{text[:40]}'"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:60]}"


async def check_gemini_api() -> tuple[bool, str]:
    """Realiza un llamado mínimo a Gemini para verificar que la API funciona (fallback)."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return False, "GEMINI_API_KEY no está configurada en .env"

    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-2.0-flash-lite")

        t0 = time.perf_counter()
        response = model.generate_content("responde solo la palabra 'ok' en minúsculas")
        latency = time.perf_counter() - t0

        text = response.text.strip().lower()
        if "ok" in text:
            return True, f"gemini-2.0-flash-lite — latencia: {latency:.1f}s"
        else:
            return False, f"Respuesta inesperada: '{text[:40]}'"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:60]}"


def check_gmail_api() -> tuple[bool, str]:
    """
    Verifica la configuración de Gmail API.
    Solo lectura — no realiza llamadas a la API ni envía nada.
    """
    credentials_path = ROOT / "core" / "credentials.json"
    token_path = ROOT / "core" / "token.json"

    if not credentials_path.exists():
        return False, "credentials.json no encontrado"

    # Verificar que credentials.json es JSON válido
    try:
        import json
        with open(credentials_path) as f:
            creds_data = json.load(f)
        # Un credentials.json de OAuth2 tiene clave "installed" o "web"
        if "installed" not in creds_data and "web" not in creds_data:
            return False, "credentials.json no parece ser de OAuth2"
    except Exception as e:
        return False, f"credentials.json inválido: {e}"

    if not token_path.exists():
        return False, "credentials.json OK pero token.json no encontrado (ejecutá el flujo OAuth)"

    # Verificar que token.json tiene los campos esperados
    try:
        import json
        with open(token_path) as f:
            token_data = json.load(f)
        if "token" not in token_data and "access_token" not in token_data:
            return False, "token.json existe pero parece inválido"
    except Exception as e:
        return False, f"token.json inválido: {e}"

    return True, "credentials.json y token.json presentes y válidos"


async def check_database() -> tuple[bool, str]:
    """Verifica que la base de datos SQLite se puede crear y que las tablas existen."""
    try:
        import aiosqlite

        db_path = ROOT / "data" / "leads.db"

        # Intentar conectar/crear la DB
        async with aiosqlite.connect(str(db_path)) as db:
            # Verificar tablas existentes
            cursor = await db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
            tables = [row[0] for row in await cursor.fetchall()]

        if not tables:
            # La DB está vacía — intentar inicializarla
            try:
                from core.database import init_db
                await init_db()
                async with aiosqlite.connect(str(db_path)) as db:
                    cursor = await db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                    tables = [row[0] for row in await cursor.fetchall()]
            except Exception:
                pass

        if tables:
            return True, f"Tablas: {', '.join(tables)}"
        else:
            return True, "DB accesible (sin tablas aún — ejecutá init_db)"

    except ImportError:
        return False, "aiosqlite no instalado"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:60]}"


async def check_websocket() -> tuple[bool, str]:
    """Verifica si el servidor FastAPI está corriendo en localhost:8000."""
    try:
        import httpx
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get("http://localhost:8000/")
        if response.status_code == 200:
            return True, "servidor activo en localhost:8000"
        else:
            return None, f"responde con status {response.status_code}"
    except ImportError:
        return None, "httpx no disponible"
    except Exception:
        # No está corriendo — no es un error crítico
        return None, "servidor no activo"


# ── Runner principal ──────────────────────────────────────────

async def main():
    header()

    results = []

    # 1. Estructura de archivos
    ok, detail = check_file_structure()
    results.append(ok)
    result_line(OK if ok else FAIL, "Estructura de archivos", detail)

    # 2. Imports Python
    ok, detail = check_python_imports()
    results.append(ok)
    result_line(OK if ok else FAIL, "Imports de agentes", detail)

    # 3. Groq API (motor principal)
    ok, detail = await check_groq_api()
    results.append(ok)
    result_line(OK if ok else FAIL, "Groq API (principal)", detail)

    # 4. Gemini API (fallback)
    ok, detail = await check_gemini_api()
    results.append(ok)
    result_line(OK if ok else FAIL, "Gemini API (fallback)", detail)

    # 5. Gmail API
    ok, detail = check_gmail_api()
    results.append(ok)
    result_line(OK if ok else FAIL, "Gmail API", detail)

    # 6. Base de datos SQLite
    ok, detail = await check_database()
    results.append(ok)
    result_line(OK if ok else FAIL, "Base de datos SQLite", detail)

    # 7. WebSocket (opcional — no cuenta como fallo)
    ok, detail = await check_websocket()
    if ok is True:
        result_line(OK, "WebSocket", detail)
    elif ok is False:
        result_line(FAIL, "WebSocket", detail)
    else:
        result_line(SKIP, "WebSocket", detail)

    passed = sum(1 for r in results if r is True)
    total = len(results)

    footer(passed, total)


if __name__ == "__main__":
    asyncio.run(main())
