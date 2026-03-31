import aiosqlite
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "leads.db"


async def init_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL,
                empresa TEXT NOT NULL,
                email TEXT,
                pais TEXT NOT NULL,
                fuente TEXT NOT NULL,
                estado TEXT DEFAULT 'nuevo',
                score REAL DEFAULT 0.0,
                web TEXT,
                instagram TEXT,
                notas TEXT,
                enriquecido_en TIMESTAMP,
                creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL,
                asunto TEXT NOT NULL,
                cuerpo TEXT NOT NULL,
                estrategia TEXT NOT NULL,
                numero_secuencia INTEGER DEFAULT 1,
                enviado INTEGER DEFAULT 0,
                enviado_en TIMESTAMP,
                respuesta_recibida INTEGER DEFAULT 0,
                FOREIGN KEY (lead_id) REFERENCES leads(id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS agent_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent TEXT NOT NULL,
                event_type TEXT NOT NULL,
                level TEXT DEFAULT 'info',
                message TEXT,
                creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()


async def get_leads(pais: str = None, estado: str = None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        query = "SELECT * FROM leads WHERE 1=1"
        params = []
        if pais:
            query += " AND pais = ?"
            params.append(pais)
        if estado:
            query += " AND estado = ?"
            params.append(estado)
        query += " ORDER BY creado_en DESC"
        async with db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def insert_lead(lead: dict) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("""
            INSERT OR IGNORE INTO leads (nombre, empresa, email, pais, fuente, estado, score, web, instagram, notas)
            VALUES (:nombre, :empresa, :email, :pais, :fuente, :estado, :score, :web, :instagram, :notas)
        """, lead)
        await db.commit()
        return cursor.lastrowid


async def update_lead_estado(lead_id: int, estado: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE leads SET estado = ? WHERE id = ?", (estado, lead_id))
        await db.commit()


async def insert_email(email: dict) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("""
            INSERT INTO emails (lead_id, asunto, cuerpo, estrategia, numero_secuencia)
            VALUES (:lead_id, :asunto, :cuerpo, :estrategia, :numero_secuencia)
        """, email)
        await db.commit()
        return cursor.lastrowid


async def delete_leads(lead_ids: list = None):
    async with aiosqlite.connect(DB_PATH) as db:
        if not lead_ids:
            await db.execute("DELETE FROM emails WHERE lead_id IN (SELECT id FROM leads)")
            await db.execute("DELETE FROM leads")
        else:
            placeholders = ",".join("?" * len(lead_ids))
            await db.execute(f"DELETE FROM emails WHERE lead_id IN ({placeholders})", lead_ids)
            await db.execute(f"DELETE FROM leads WHERE id IN ({placeholders})", lead_ids)
        await db.commit()


async def get_emails(lead_id: int = None, enviado: bool = None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        query = "SELECT * FROM emails WHERE 1=1"
        params = []
        if lead_id is not None:
            query += " AND lead_id = ?"
            params.append(lead_id)
        if enviado is not None:
            query += " AND enviado = ?"
            params.append(1 if enviado else 0)
        async with db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def update_email(email_id: int, asunto: str, cuerpo: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE emails SET asunto = ?, cuerpo = ? WHERE id = ?",
            (asunto, cuerpo, email_id)
        )
        await db.commit()
