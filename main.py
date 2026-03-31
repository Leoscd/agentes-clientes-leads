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

# Intervalo en segundos entre cada ciclo del scheduler (3600 = 1 hora)
SCHEDULER_INTERVAL_SECONDS = 3600


async def _scheduler_loop():
    """
    Tarea de fondo que ejecuta SchedulerAgent.check_followups() cada hora.
    Arranca con un retraso inicial de 60 s para dar tiempo al servidor a
    estabilizarse antes del primer ciclo.
    """
    await asyncio.sleep(60)  # espera inicial
    while True:
        try:
            from agents.scheduler import SchedulerAgent
            from core.models import AgentCommand
            agent = SchedulerAgent()
            cmd = AgentCommand(text="check")
            await agent.run(cmd)
        except Exception as exc:
            await ws_manager.send_log(f"[scheduler_loop] Error: {exc}", "err")
        await asyncio.sleep(SCHEDULER_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    print("\n✓ Base de datos lista")
    print("✓ Servidor activo en http://localhost:8000")
    print("  Abriendo dashboard...\n")
    # Arranca el scheduler en background
    scheduler_task = asyncio.create_task(_scheduler_loop())
    print("✓ Scheduler de follow-ups activo (ciclo cada 1 hora)\n")
    yield
    # Cancelar el scheduler al apagar el servidor
    scheduler_task.cancel()
    try:
        await scheduler_task
    except asyncio.CancelledError:
        pass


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
from api.routes_scheduler import router as scheduler_router
app.include_router(leads_router, prefix="/api")
app.include_router(agents_router, prefix="/api")
app.include_router(emails_router, prefix="/api")
app.include_router(scheduler_router, prefix="/api")


if __name__ == "__main__":
    webbrowser.open("http://localhost:8000")
    uvicorn.run("main:app", host="localhost", port=8000, reload=True)
