"""
Script de un solo uso para completar el flujo OAuth de Gmail.
Genera core/token.json que usa el sistema para enviar emails.

Uso (desde la raíz del proyecto):
    python3 dev_agents/setup_gmail_oauth.py
"""

from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.send",
          "https://www.googleapis.com/auth/gmail.readonly"]

ROOT = Path(__file__).parent.parent
CREDENTIALS_PATH = ROOT / "core" / "credentials.json"
TOKEN_PATH = ROOT / "core" / "token.json"

if not CREDENTIALS_PATH.exists():
    print(f"ERROR: No se encontró {CREDENTIALS_PATH}")
    raise SystemExit(1)

print("=" * 55)
print("  Gmail OAuth — SoyLeo AI")
print("=" * 55)
print()
print("Se iniciará un servidor local en el puerto 8080.")
print("Copiá la URL que aparece a continuación y abrila")
print("en tu navegador de Windows.")
print()
print("Iniciá sesión con leodiazdt@gmail.com y aceptá los permisos.")
print()

flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)

# open_browser=False porque estamos en WSL sin navegador.
# El método imprime la URL en consola para copiar y pegar.
creds = flow.run_local_server(
    host="localhost",
    port=0,
    open_browser=False,
    authorization_prompt_message="URL para autorizar:\n{url}\n",
    success_message="Autorización completada. Podés cerrar esta pestaña.",
)

TOKEN_PATH.write_text(creds.to_json())
print()
print(f"✓ token.json guardado en {TOKEN_PATH}")
print("Gmail OAuth configurado correctamente.")
