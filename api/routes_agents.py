import asyncio
from fastapi import APIRouter

from core.models import AgentCommand, AgentResult
from core.state_manager import state_manager

router = APIRouter(tags=["agents"])


async def _dispatch_command(command: AgentCommand):
    """Intenta delegar el comando al agente interlocutor si está disponible."""
    try:
        from dev_agents.agente_c_interlocutor import InterlocutorAgent
        agent = InterlocutorAgent()
        await agent.handle(command)
    except Exception as exc:
        from core.websocket_manager import ws_manager
        await ws_manager.send_log(f"error procesando comando: {exc}", "err")


@router.post("/command")
async def post_command(command: AgentCommand):
    asyncio.create_task(_dispatch_command(command))
    return AgentResult(success=True, message="procesando...", intent=None, data={})


@router.get("/agents/status")
async def get_agents_status():
    return {
        "flow": state_manager.flow.value,
        "agents": {agent: status.value for agent, status in state_manager.agents.items()},
    }
