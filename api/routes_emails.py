import asyncio
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException

from core.database import get_emails, insert_email
from core.websocket_manager import ws_manager

router = APIRouter(prefix="/emails", tags=["emails"])

DRAFTS_DIR = Path(__file__).parent.parent / "data" / "emails_draft"


@router.get("")
async def list_emails(lead_id: Optional[int] = None, enviado: Optional[bool] = None):
    return await get_emails(lead_id=lead_id, enviado=enviado)


@router.get("/preview/{lead_id}")
async def preview_email(lead_id: int):
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    draft_path = DRAFTS_DIR / f"lead_{lead_id}.txt"
    if not draft_path.exists():
        raise HTTPException(status_code=404, detail=f"Sin borrador para lead {lead_id}")
    content = draft_path.read_text(encoding="utf-8")
    return {"lead_id": lead_id, "draft": content}


async def _generate_emails(lead_ids: list, estrategia: str):
    """Tarea en background: genera emails para los leads indicados."""
    try:
        from agents.agente_c_redactor import generate_emails
        await generate_emails(lead_ids=lead_ids, estrategia=estrategia)
    except ImportError:
        await ws_manager.send_log(
            f"agente redactor no disponible — generacion simulada para {len(lead_ids)} lead(s)",
            "warn",
        )
        await ws_manager.send_chat(
            f"Emails marcados para generacion ({estrategia}) para {len(lead_ids)} lead(s). "
            "El agente redactor se activara cuando este disponible."
        )
    except Exception as exc:
        await ws_manager.send_log(f"error al generar emails: {exc}", "err")


async def _send_emails(email_ids: list):
    """Tarea en background: envia los emails indicados."""
    try:
        from agents.agente_d_sender import send_emails
        await send_emails(email_ids=email_ids)
    except ImportError:
        await ws_manager.send_log(
            f"agente sender no disponible — envio simulado para {len(email_ids)} email(s)",
            "warn",
        )
        await ws_manager.send_chat(
            f"Envio solicitado para {len(email_ids)} email(s). "
            "El agente sender se activara cuando este disponible."
        )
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
