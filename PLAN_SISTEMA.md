# SoyLeo AI — Sistema de Agentes para Captación de Clientes

## Descripción del Proyecto

Sistema de agentes de IA para automatizar la captación y seguimiento de estudios de arquitectura como potenciales clientes de los servicios de Leo Diaz (arquitecto + ML engineer).

El sistema permite:
- Buscar estudios de arquitectura en Google e Instagram por país
- Gestionar leads en una base de datos local
- Generar emails personalizados con la voz de Leo (según SERVICE_PROFILE.md)
- Enviar emails desde Gmail evitando carpeta de spam
- Contestar respuestas recibidas con seguimiento inteligente
- Visualizar todo el proceso desde un dashboard

**Cerebro del sistema:** Gemini 2.0 Flash (cuenta AI Studio de Leo, capa gratuita)
**Email:** Gmail API con OAuth2
**Dashboard:** navegador local → `localhost:8000`
**Base de datos:** SQLite local (un archivo, sin instalación)
**Repositorio:** GitHub (luego deployable a Railway para compartir con alumnos)

---

## Estructura del Proyecto

```
soyleoai/
├── start.py                  ← punto de entrada, abre dashboard + inicia sistema
├── SERVICE_PROFILE.md        ← voz de Leo, reglas de email, servicios (existente)
├── dashboard.html            ← UI visual (existente, se sirve desde backend)
├── requirements.txt
├── .env                      ← GEMINI_API_KEY, Gmail credentials (gitignored)
├── .gitignore
│
├── dev_agents/               ← agentes que CONSTRUYEN el sistema
│   ├── agente_a_skills.py    ← crea archivos .md de skills
│   ├── agente_b_scripts.py   ← genera código Python desde skills .md
│   ├── agente_c_dashboard.py ← orquesta + sirve el dashboard
│   └── agente_d_tester.py    ← verifica que cada componente funciona
│
├── agents/                   ← agentes de PRODUCCIÓN (generados por Agente B)
│   ├── base_agent.py         ← clase base compartida
│   ├── scraper.py            ← busca leads en Google/Instagram
│   ├── enricher.py           ← enriquece datos de leads
│   ├── redactor.py           ← genera emails con Gemini + SERVICE_PROFILE
│   └── sender.py             ← envía por Gmail API
│
├── skills/                   ← archivos .md que definen cada habilidad
│   ├── _template.md          ← plantilla canónica
│   ├── skill_google_search.md
│   ├── skill_instagram_scrape.md
│   ├── skill_lead_enricher.md
│   ├── skill_email_writer.md
│   ├── skill_email_sequence.md
│   ├── skill_gmail_sender.md
│   └── skill_reply_handler.md ← nueva: maneja respuestas recibidas
│
├── core/
│   ├── models.py             ← Lead, Email, AgentCommand (Pydantic)
│   ├── database.py           ← SQLite async
│   ├── state_manager.py      ← estado de cada agente en memoria
│   └── websocket_manager.py  ← eventos en tiempo real al dashboard
│
├── api/
│   ├── routes_leads.py       ← CRUD leads
│   ├── routes_agents.py      ← POST /api/command
│   ├── routes_emails.py      ← generar, preview, enviar
│   └── routes_ws.py          ← WebSocket /ws
│
└── data/                     ← gitignored
    ├── leads.db
    ├── emails_draft/
    └── exports/
```

---

## Los 4 Agentes de Desarrollo (Meta-Agentes)

Estos agentes existen para CONSTRUIR y mantener el sistema. Corren dentro de Claude Code.

---

### Agente A — Skill Architect

**Qué hace:** Crea los archivos `.md` en `/skills/` que definen cada habilidad del sistema.

**Cómo trabaja:**
1. Lee `SERVICE_PROFILE.md` para entender el contexto del negocio
2. Lee `skills/_template.md` como formato canónico
3. Recibe una descripción en lenguaje natural (ej: "skill para buscar arquitectos en Google")
4. Genera el archivo `.md` completo con todas las secciones requeridas
5. Valida que el archivo esté completo antes de guardarlo

**Skills propias que necesita:**
- Leer archivos `.md` del proyecto
- Escribir archivos `.md` nuevos
- Validar estructura de markdown por secciones

**Output:** `skills/skill_[nombre].md`

---

### Agente B — Script Builder

**Qué hace:** Lee los archivos `.md` de skills y genera el código Python de cada agente de producción.

**Cómo trabaja:**
1. Recibe una lista de skills `.md` + nombre del agente a generar
2. Parsea cada skill: extrae inputs, outputs, prompt de Gemini, dependencias pip
3. Genera el archivo `.py` completo que hereda de `base_agent.py`
4. Valida sintaxis con `ast.parse()` — hasta 2 reintentos si hay error
5. Guarda en `agents/[nombre].py`

**Skills propias que necesita:**
- Parsear markdown estructurado (sección por sección)
- Generar código Python válido
- Validar sintaxis antes de guardar
- Actualizar `requirements.txt` con nuevas dependencias

**Output:** `agents/scraper.py`, `agents/redactor.py`, etc.

---

### Agente C — Interlocutor + Dashboard

**Qué hace:** Es el cerebro operativo del sistema terminado. Orquesta los agentes de producción y sirve el dashboard visual.

**Cómo trabaja:**
1. Inicia el servidor FastAPI que sirve `dashboard.html`
2. Abre Chrome automáticamente en `localhost:8000`
3. Recibe comandos desde el chat del dashboard
4. Clasifica la intención del usuario con Gemini Flash (rápido y gratis)
5. Despacha al agente de producción correspondiente
6. Emite eventos en tiempo real al dashboard via WebSocket
7. Mantiene el estado del flujo: IDLE → BUSCANDO → LEADS_LISTOS → GENERANDO → ENVIANDO

**Flujo de estados:**
```
Usuario: "buscar estudios en Argentina"
    ↓
Agente C clasifica → SEARCH_LEADS (país: AR)
    ↓
Activa scraper.py → leads aparecen en tabla del dashboard
    ↓
Dashboard muestra chips: [generar emails] [filtrar] [exportar CSV]
    ↓
Usuario: "generar emails"
    ↓
Agente C pregunta estrategia: [clase gratis] [diagnóstico] [ver web]
    ↓
Activa redactor.py → genera emails personalizados
    ↓
Dashboard muestra preview → usuario confirma → sender.py envía
```

**Skills propias que necesita:**
- Clasificar intención en lenguaje natural (Gemini)
- Mantener máquina de estados
- Broadcast de eventos por WebSocket
- Abrir navegador automáticamente

**Output:** servidor corriendo + dashboard interactivo

---

### Agente D — Tester

**Qué hace:** Verifica que cada componente del sistema funciona correctamente antes de usarlo en producción.

**Cómo trabaja:**
1. Para cada agente generado por Agente B, crea un test básico
2. Verifica que los archivos `.md` de skills tienen todas las secciones
3. Prueba la conexión a Gemini API con un prompt mínimo
4. Prueba la conexión a Gmail API (solo lectura, no envía)
5. Verifica que el dashboard carga correctamente
6. Genera un reporte de estado: ✓ / ✗ por componente

**Skills propias que necesita:**
- Ejecutar tests Python (`pytest` o tests propios)
- Validar estructura de archivos `.md`
- Hacer llamadas de prueba a APIs externas
- Generar reporte de resultados legible

**Output:** reporte de estado del sistema antes de cada sesión de uso

---

## Los 7 Agentes de Producción (los que hacen el trabajo real)

| Agente | Skill base | Qué hace |
|--------|-----------|---------|
| **Scraper** | skill_google_search + skill_instagram_scrape | Busca estudios por país |
| **Enricher** | skill_lead_enricher | Completa datos faltantes (email, web) |
| **Redactor** | skill_email_writer + skill_email_sequence | Genera emails con voz de Leo |
| **Sender** | skill_gmail_sender | Envía por Gmail evitando spam |
| **Reply Handler** | skill_reply_handler | Lee y clasifica respuestas recibidas |
| **Scheduler** | skill_email_sequence | Programa seguimientos (día 5, día 10) |
| **Exporter** | (sin skill propia) | Exporta leads a CSV |

---

## Skills Necesarias — Listado Completo

| Skill | Usado por | Necesita Gemini |
|-------|-----------|-----------------|
| `skill_google_search.md` | Scraper | No (búsqueda directa) |
| `skill_instagram_scrape.md` | Scraper | No (datos públicos) |
| `skill_lead_enricher.md` | Enricher | Sí (extraer datos de páginas) |
| `skill_email_writer.md` | Redactor | Sí (generación de texto) |
| `skill_email_sequence.md` | Redactor, Scheduler | Sí (estrategia de secuencia) |
| `skill_gmail_sender.md` | Sender | No (solo Gmail API) |
| `skill_reply_handler.md` | Reply Handler | Sí (clasificar respuestas) |

---

## Tecnologías

| Componente | Tecnología | Costo |
|-----------|-----------|-------|
| IA cerebro | Gemini 2.0 Flash (AI Studio) | Gratis |
| Backend | FastAPI + uvicorn | Gratis |
| Base de datos | SQLite (archivo local) | Gratis |
| Email | Gmail API + OAuth2 | Gratis |
| Scraping | googlesearch-python + httpx + BeautifulSoup4 | Gratis |
| Real-time | WebSocket nativo FastAPI | Gratis |
| Hosting futuro | Railway o Render | Gratis (tier básico) |

---

## Fases de Construcción

### Fase 1 — Fundación ✅ COMPLETA
- [x] Crear estructura de carpetas
- [x] `requirements.txt`
- [x] `.env` con variables de entorno (GEMINI_API_KEY configurada)
- [x] `core/models.py` (Lead, Email, AgentCommand)
- [x] `core/database.py` (SQLite — incluye columna `enriquecido_en`)
- [x] `agents/base_agent.py`
- [ ] `.gitignore` — pendiente
- [ ] Repo en GitHub — pendiente

**Test:** importar base_agent sin error

### Fase 2 — Agente A genera las Skills ✅ COMPLETA
- [x] `skills/_template.md`
- [x] 7 archivos `.md` de skills generados por Agente A
- [x] Revisión de cada skill

**Test:** cada `.md` tiene todas las secciones requeridas (Agente D) ✓

### Fase 3 — Agentes de Producción ✅ COMPLETA
- [x] `agents/scraper.py` (Google + Instagram, async, deduplicación, rate limiting)
- [x] `agents/enricher.py` (httpx + BeautifulSoup + Gemini, semáforo 5 paralelos)
- [x] `agents/redactor.py` (Gemini, secuencia 3 emails, vos/tú por país, 120 palabras)
- [x] `agents/sender.py` (Gmail API OAuth2, límite 30/día, reintentos)
- [x] `agents/reply_handler.py` (clasificación INTERESADO/NO_INTERESADO/etc, alertas JSON)

**Test:** sintaxis Python válida en todos los archivos ✓ (pendiente: test de imports con deps instaladas)

### Fase 4 — Backend + Dashboard ✅ COMPLETA
- [x] `main.py` (FastAPI, sirve dashboard.html, WebSocket en /ws)
- [x] `core/websocket_manager.py`
- [x] `core/state_manager.py`
- [x] `api/routes_leads.py`, `routes_agents.py`, `routes_emails.py`
- [x] `dev_agents/agente_c_interlocutor.py` (clasifica intents, despacha agentes)
- [x] `start.py` (abre navegador + inicia servidor)
- [ ] `dashboard.html` — conectar WebSocket al backend (pendiente ajustes menores)

**Test:** `python3 start.py` → dashboard abre en Chrome con WebSocket conectado

### Fase 5 — Integraciones Reales ⏳ PRÓXIMA
- [ ] Instalar dependencias: `pip3 install -r requirements.txt`
- [ ] Test Gemini API (GEMINI_API_KEY ya configurada en `.env`)
- [ ] Conexión Gmail API (OAuth2 setup — poner `credentials.json` en `core/`)
- [ ] Test scraper real: buscar 1 lead
- [ ] Test redactor: generar email con Gemini + SERVICE_PROFILE.md
- [ ] Test sender: enviar email de prueba a email propio

**Test (Agente D):** buscar 1 lead real → generar email → ver preview → enviar a email propio

### Fase 6 — Reply Handler + Secuencia
- [ ] Leer inbox de Gmail y clasificar respuestas (ReplyHandlerAgent ya implementado)
- [ ] Programar follow-up día 5 y día 10
- [ ] Integrar al dashboard (nueva sección "Respuestas")

### Fase 7 — Deploy (opcional, para compartir)
- [ ] Dockerizar o configurar para Railway
- [ ] URL pública para alumnos

---

## Cómo se usa el sistema terminado

```bash
# Una vez configurado:
python start.py

# → abre Chrome en localhost:8000
# → dashboard activo con chat y tabla de leads
```

Desde el dashboard:
1. Escribir "buscar arquitectos en Chile"
2. Ver leads aparecer en tiempo real
3. Seleccionar leads de interés
4. Elegir estrategia de email
5. Ver preview del email generado
6. Confirmar envío
7. Ver seguimientos programados
