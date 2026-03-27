# Skill: Reply Handler

## Metadata
- **ID**: skill_reply_handler
- **Version**: 1.0
- **Category**: classification
- **Requiere Gemini**: si
- **Modelo**: gemini-2.0-flash-exp

## Propósito
Leer el inbox de Gmail, identificar respuestas de leads conocidos y clasificar cada respuesta con Gemini según la intención del remitente.

## Inputs
| Parámetro | Tipo | Requerido | Descripción |
|-----------|------|-----------|-------------|
| horas_atras | int | no | Ventana de tiempo hacia atrás para leer el inbox en horas (default: 24) |
| lead_emails | list | si | Lista de strings con los emails conocidos de leads activos |

## Outputs
| Campo | Tipo | Descripción |
|-------|------|-------------|
| respuestas | list | Lista de dicts con lead_id, email_remitente, mensaje, clasificacion, intencion |
| total | int | Cantidad de respuestas de leads encontradas en el período |

## Dependencias pip
- google-auth
- google-auth-oauthlib
- google-api-python-client

## Prompt Gemini

```
System:
Sos un clasificador de respuestas de email para un sistema SDR de ventas B2B.
Leo Diaz (arquitecto y ML engineer) envía emails a estudios de arquitectura ofreciendo servicios de IA.

Tu tarea es analizar la respuesta de un lead y:
1. Clasificarla en UNA de estas categorías exactas:
   - INTERESADO: el lead muestra interés en saber más o en agendar algo
   - NO_INTERESADO: el lead rechaza explícitamente o pide no recibir más emails
   - PIDE_INFO: el lead hace una pregunta concreta sobre los servicios o precios
   - FUERA_DE_OFICINA: respuesta automática de ausencia
   - OTRO: no entra en ninguna categoría anterior

2. Extraer la intención principal en UNA oración en español, concisa y directa.

Devolvé ÚNICAMENTE un JSON con dos claves: "clasificacion" y "intencion".
No agregues explicaciones fuera del JSON.

User:
Email de respuesta recibido:

De: {email_remitente}
Asunto: {asunto}
Cuerpo:
{cuerpo_email}
```

## Notas de implementación
- Usar el mismo `credentials.json` y `token.json` del core (mismos que usa `skill_gmail_sender`)
- Query de búsqueda en Gmail API: `is:inbox newer_than:{horas_atras}h` — filtrar solo mensajes cuyo remitente esté en `lead_emails`
- Cruzar el `email_remitente` contra `lead_emails` para encontrar el `lead_id` correspondiente; si no hay match exacto, intentar match parcial por dominio
- Si el cuerpo del email supera 2000 caracteres, truncar antes de enviarlo a Gemini
- Loguear cada clasificación en la tabla `respuestas_leads` de la DB con: lead_id, email_remitente, clasificacion, intencion, timestamp
- Si la clasificación es NO_INTERESADO, marcar al lead como `activo: false` en la DB (detener secuencia automáticamente)
- Si la clasificación es INTERESADO o PIDE_INFO, crear una alerta para Leo (escribir en `data/alertas_pendientes.json`)
- Procesar emails en orden cronológico de más reciente a más antiguo

## Ejemplo de uso
```python
from skills.skill_reply_handler import run

lead_emails_activos = [
    "ariel@behrensarquitectos.com.ar",
    "valentina@torresarquitectura.cl",
    "contacto@pgaarquitectos.com.uy"
]

resultado = run(
    horas_atras=24,
    lead_emails=lead_emails_activos
)

print(resultado["total"])  # 2

for r in resultado["respuestas"]:
    print(r["email_remitente"], "->", r["clasificacion"])
```

## Output esperado (JSON)
```json
{
  "total": 2,
  "respuestas": [
    {
      "lead_id": 42,
      "email_remitente": "ariel@behrensarquitectos.com.ar",
      "mensaje": "Hola Leo, me interesa la clase gratuita. ¿Cuándo podemos coordinar?",
      "clasificacion": "INTERESADO",
      "intencion": "El lead quiere agendar la clase gratuita de 30 minutos.",
      "timestamp": "2026-03-26T10:15:00Z"
    },
    {
      "lead_id": 87,
      "email_remitente": "contacto@pgaarquitectos.com.uy",
      "mensaje": "Gracias por escribir, pero por el momento no estamos buscando incorporar nuevas herramientas.",
      "clasificacion": "NO_INTERESADO",
      "intencion": "El lead rechaza el ofrecimiento indicando que no buscan nuevas herramientas ahora.",
      "timestamp": "2026-03-26T08:42:00Z"
    }
  ]
}
```
