from pydantic import BaseModel, EmailStr
from typing import Optional, List
from datetime import datetime
from enum import Enum


class LeadEstado(str, Enum):
    nuevo = "nuevo"
    contactado = "contactado"
    respondio = "respondio"
    descartado = "descartado"


class Lead(BaseModel):
    id: Optional[int] = None
    nombre: str
    empresa: str
    email: Optional[str] = None
    pais: str  # AR, CL, UY, PY, ES
    fuente: str  # Google, Instagram
    estado: LeadEstado = LeadEstado.nuevo
    score: float = 0.0
    web: Optional[str] = None
    instagram: Optional[str] = None
    notas: Optional[str] = None
    creado_en: Optional[datetime] = None


class Email(BaseModel):
    id: Optional[int] = None
    lead_id: int
    asunto: str
    cuerpo: str
    estrategia: str  # clase_gratis, diagnostico, ver_web
    numero_secuencia: int = 1  # 1, 2 (dia 5), 3 (dia 10)
    enviado: bool = False
    enviado_en: Optional[datetime] = None
    respuesta_recibida: bool = False


class AgentCommand(BaseModel):
    text: str
    selected_leads: List[int] = []
    active_email_id: Optional[int] = None
    params: dict = {}


class AgentResult(BaseModel):
    success: bool
    intent: Optional[str] = None
    message: str
    data: dict = {}


class AgentEvent(BaseModel):
    agent: str
    event_type: str  # log, chat, leads_update, chips_update, stats, status
    level: str = "info"  # info, ok, err, warn
    data: dict = {}
    text: Optional[str] = None
