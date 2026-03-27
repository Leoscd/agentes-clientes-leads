import asyncio
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from core.database import init_db
from core.websocket_manager import ws_manager

BASE_DIR = Path(__file__).parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    print("\n✓ Base de datos lista")
    print("✓ Servidor activo en http://localhost:8000")
    print("  Abriendo dashboard...\n")
    yield


app = FastAPI(title="SoyLeo AI — Agente SDR", lifespan=lifespan)


@app.get("/")
async def dashboard():
    return FileResponse(BASE_DIR / "dashboard.html")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        await ws_manager.send_log("Sistema conectado y listo", "ok")
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


from api.routes_leads import router as leads_router
from api.routes_agents import router as agents_router
from api.routes_emails import router as emails_router
app.include_router(leads_router, prefix="/api")
app.include_router(agents_router, prefix="/api")
app.include_router(emails_router, prefix="/api")


if __name__ == "__main__":
    webbrowser.open("http://localhost:8000")
    uvicorn.run("main:app", host="localhost", port=8000, reload=True)
