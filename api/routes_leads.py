from fastapi import APIRouter, HTTPException
from typing import Optional

from core.models import Lead, LeadEstado
from core.database import get_leads, insert_lead, update_lead_estado

router = APIRouter(prefix="/leads", tags=["leads"])


@router.get("")
async def list_leads(pais: Optional[str] = None, estado: Optional[str] = None):
    return await get_leads(pais=pais, estado=estado)


@router.post("", status_code=201)
async def create_lead(lead: Lead):
    lead_dict = lead.model_dump(exclude={"id", "creado_en"})
    lead_dict["estado"] = lead_dict["estado"].value if hasattr(lead_dict["estado"], "value") else lead_dict["estado"]
    new_id = await insert_lead(lead_dict)
    if not new_id:
        raise HTTPException(status_code=400, detail="No se pudo insertar el lead")
    return {**lead_dict, "id": new_id}


@router.patch("/{lead_id}/estado")
async def patch_estado(lead_id: int, body: dict):
    estado = body.get("estado")
    if not estado:
        raise HTTPException(status_code=422, detail="Falta el campo 'estado'")
    estados_validos = [e.value for e in LeadEstado]
    if estado not in estados_validos:
        raise HTTPException(status_code=422, detail=f"Estado invalido. Opciones: {estados_validos}")
    await update_lead_estado(lead_id, estado)
    return {"ok": True, "lead_id": lead_id, "estado": estado}


@router.delete("/{lead_id}")
async def delete_lead(lead_id: int):
    await update_lead_estado(lead_id, LeadEstado.descartado.value)
    return {"ok": True, "lead_id": lead_id, "estado": "descartado"}


@router.get("/stats")
async def get_stats():
    all_leads = await get_leads()
    total = len(all_leads)

    por_pais: dict = {}
    por_estado: dict = {}

    for lead in all_leads:
        pais = lead.get("pais", "desconocido")
        estado = lead.get("estado", "desconocido")
        por_pais[pais] = por_pais.get(pais, 0) + 1
        por_estado[estado] = por_estado.get(estado, 0) + 1

    return {"total": total, "por_pais": por_pais, "por_estado": por_estado}
