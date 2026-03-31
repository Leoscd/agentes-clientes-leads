import asyncio
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core.database import get_emails, insert_email
from core.websocket_manager import ws_manager

router = APIRouter(prefix="/emails", tags=["emails"])


class EmailUpdate(BaseModel):
    asunto: str
    cuerpo: str

DRAFTS_DIR = Path(__file__).parent.parent / "data" / "emails_draft"


@router.get("")
async def list_emails(lead_id: Optional[int] = None, enviado: Optional[bool] = None):
    return await get_emails(lead_id=lead_id, enviado=enviado)


@router.get("/preview/{lead_id}")
async def preview_email(lead_id: int):
    from core.database import DB_PATH
    import aiosqlite

    # Obtener el email_id real del último email para este lead
    email_id = None
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, asunto, cuerpo FROM emails WHERE lead_id = ? ORDER BY id DESC LIMIT 1",
            (lead_id,)
        ) as cur:
            row = await cur.fetchone()
    if row:
        email_id = row["id"]
        return {"lead_id": lead_id, "email_id": email_id, "draft": row["cuerpo"]}

    # Fallback al archivo en disco si no hay registro en DB
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    draft_path = DRAFTS_DIR / f"lead_{lead_id}.txt"
    if not draft_path.exists():
        raise HTTPException(status_code=404, detail=f"Sin borrador para lead {lead_id}")
    return {"lead_id": lead_id, "email_id": None, "draft": draft_path.read_text(encoding="utf-8")}


@router.get("/with-leads")
async def list_emails_with_leads():
    """Devuelve emails con datos del lead asociado."""
    from core.database import DB_PATH
    import aiosqlite
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT e.id, e.lead_id, e.asunto, e.cuerpo, e.estrategia,
                   e.enviado, e.enviado_en, e.numero_secuencia,
                   l.empresa, l.nombre, l.email as lead_email, l.pais
            FROM emails e
            JOIN leads l ON e.lead_id = l.id
            ORDER BY e.id DESC
        """) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


@router.put("/{email_id}")
async def update_email_draft(email_id: int, body: EmailUpdate):
    from core.database import update_email
    await update_email(email_id, body.asunto, body.cuerpo)
    return {"success": True}


async def _generate_emails(lead_ids: list, estrategia: str):
    """Tarea en background: genera emails para los leads indicados."""
    try:
        from agents.redactor import RedactorAgent
        from core.models import AgentCommand
        agent = RedactorAgent()
        cmd = AgentCommand(text="generar emails", params={"lead_ids": lead_ids, "estrategia": estrategia})
        await agent.run(cmd)
    except Exception as exc:
        await ws_manager.send_log(f"error al generar emails: {exc}", "err")


async def _send_emails(email_ids: list):
    """Tarea en background: envia los emails indicados."""
    try:
        from agents.sender import SenderAgent
        from core.models import AgentCommand
        agent = SenderAgent()
        cmd = AgentCommand(text="enviar emails", params={"email_ids": email_ids})
        await agent.run(cmd)
    except Exception as exc:
        await ws_manager.send_log(f"error al enviar emails: {exc}", "err")


@router.post("/generate", status_code=202)
async def generate_emails(body: dict):
    lead_ids = body.get("lead_ids", [])
    estrategia = body.get("estrategia", "clase_gratis")
    if not lead_ids:
        raise HTTPException(status_code=422, detail="Se requiere al menos un lead_id")
    asyncio.create_task(_generate_emails(lead_ids, estrategia))
    return {"success": True, "message": f"Generando emails para {len(lead_ids)} lead(s)..."}


@router.post("/send", status_code=202)
async def send_emails(body: dict):
    email_ids = body.get("email_ids", [])
    if not email_ids:
        raise HTTPException(status_code=422, detail="Se requiere al menos un email_id")
    asyncio.create_task(_send_emails(email_ids))
    return {"success": True, "message": f"Enviando {len(email_ids)} email(s)..."}
