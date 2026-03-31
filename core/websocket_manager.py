from fastapi import WebSocket
from typing import List
import json


class WebSocketManager:
    def __init__(self):
        self.active: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, data: dict):
        message = json.dumps(data, ensure_ascii=False, default=str)
        for ws in list(self.active):
            try:
                await ws.send_text(message)
            except Exception:
                self.disconnect(ws)

    async def send_log(self, text: str, level: str = "info"):
        await self.broadcast({"type": "log", "text": text, "level": level})

    async def send_chat(self, text: str):
        await self.broadcast({"type": "chat", "text": text})

    async def send_leads_update(self, leads: list):
        await self.broadcast({"type": "leads_update", "data": leads})

    async def send_chips(self, chips: list):
        await self.broadcast({"type": "chips_update", "chips": chips})

    async def send_stats(self, stats: dict):
        await self.broadcast({"type": "stats", "data": stats})

    async def send_agent_status(self, agent: str, status: str, detail: str = ""):
        await self.broadcast({
            "type": "agent_status",
            "agent": agent,
            "status": status,
            "detail": detail
        })

    async def send_email_update(self, email_id: int, asunto: str, cuerpo: str):
        await self.broadcast({
            "type": "email_update",
            "email_id": email_id,
            "asunto": asunto,
            "cuerpo": cuerpo,
        })


ws_manager = WebSocketManager()
