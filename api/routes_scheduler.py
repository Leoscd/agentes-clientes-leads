"""
Rutas del SchedulerAgent.

  GET  /api/scheduler/pending  — lista follow-ups pendientes de envío
  POST /api/scheduler/run      — dispara el chequeo manualmente
  POST /api/scheduler/schedule — programa un follow-up específico (lead + secuencia)
"""

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.models import AgentCommand

router = APIRouter(prefix="/scheduler", tags=["scheduler"])


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #

def _get_agent():
    from agents.scheduler import SchedulerAgent
    return SchedulerAgent()


# --------------------------------------------------------------------------- #
# Schemas de request                                                           #
# --------------------------------------------------------------------------- #

class ScheduleRequest(BaseModel):
    lead_id: int
    sequence_number: int  # 2 = día 5, 3 = día 10


# --------------------------------------------------------------------------- #
# Endpoints                                                                    #
# --------------------------------------------------------------------------- #

@router.get("/pending")
async def get_pending_followups():
    """
    Retorna todos los emails de seguimiento (secuencia 2 ó 3) aún no enviados.
    """
    agent = _get_agent()
    pending = await agent.get_pending_followups()
    return {"count": len(pending), "pending": pending}


@router.post("/run", status_code=202)
async def run_scheduler():
    """
    Dispara el chequeo del scheduler en background.
    Detecta leads con 5 o 10 días desde el email inicial y crea los follow-ups.
    """
    async def _run():
        agent = _get_agent()
        cmd = AgentCommand(text="check")
        await agent.run(cmd)

    asyncio.create_task(_run())
    return {"success": True, "message": "Scheduler iniciado — revisa los logs y WebSocket"}


@router.post("/schedule", status_code=201)
async def schedule_followup(body: ScheduleRequest):
    """
    Programa manualmente un follow-up para un lead específico.
    sequence_number: 2 = día 5, 3 = día 10
    """
    if body.sequence_number not in (2, 3):
        raise HTTPException(
            status_code=422,
            detail="sequence_number debe ser 2 (día 5) o 3 (día 10)",
        )

    agent = _get_agent()
    try:
        result = await agent.schedule_followup(body.lead_id, body.sequence_number)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return {"success": True, **result}
