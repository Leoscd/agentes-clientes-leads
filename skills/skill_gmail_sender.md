# Skill: Gmail Sender

## Metadata
- **ID**: skill_gmail_sender
- **Version**: 1.0
- **Category**: delivery
- **Requiere Gemini**: no
- **Modelo**: ninguno

## Propósito
Enviar un email desde la cuenta Gmail de Leo usando la API oficial de Google con autenticación OAuth2.

## Inputs
| Parámetro | Tipo | Requerido | Descripción |
|-----------|------|-----------|-------------|
| destinatario | str | si | Dirección de email del lead, ej: "contacto@estudio.com" |
| asunto | str | si | Línea de asunto del email |
| cuerpo | str | si | Cuerpo del email en texto plano |
| lead_id | int | si | ID del lead en la DB para loguear el envío |

## Outputs
| Campo | Tipo | Descripción |
|-------|------|-------------|
| message_id | str | ID del mensaje asignado por Gmail |
| enviado | bool | True si el envío fue exitoso, False si falló |
| timestamp | str | Fecha y hora del envío en formato ISO 8601 UTC |

## Dependencias pip
- google-auth
- google-auth-oauthlib
- google-api-python-client

## Notas de implementación
- Usar OAuth2 con el archivo `credentials.json` ubicado en `core/credentials.json`; el token se refresca automáticamente desde `core/token.json`
- El remitente siempre es la cuenta de Leo; no exponer la dirección en este archivo
- Límite diario: máximo 30 emails por día para empezar (evitar que Gmail marque la cuenta como spam); llevar un contador en DB o archivo `data/envios_diarios.json`
- Si se alcanza el límite diario, retornar `enviado: False` con un mensaje de error descriptivo sin lanzar excepción
- Loguear cada envío en la tabla `emails_enviados` de la DB con: lead_id, message_id, destinatario, asunto, timestamp, exitoso (bool)
- El cuerpo se envía como `text/plain`; no usar HTML por ahora para maximizar deliverability
- Si falla el envío por error de red, reintentar una sola vez después de 3 segundos; si falla de nuevo, retornar `enviado: False`
- Nunca loguear el cuerpo completo del email en logs de texto plano (privacidad); sí loguear asunto y lead_id

## Ejemplo de uso
```python
from skills.skill_gmail_sender import run

resultado = run(
    destinatario="ariel@behrensarquitectos.com.ar",
    asunto="IA para estudios de arquitectura residencial — Leo Diaz",
    cuerpo="Ariel, trabajar en arquitectura residencial de alta gama implica...",
    lead_id=42
)

print(resultado["enviado"])     # True
print(resultado["message_id"])  # "18e4f2a3b1c9d076"
print(resultado["timestamp"])   # "2026-03-26T15:00:00Z"
```

## Output esperado (JSON)

Caso exitoso:
```json
{
  "message_id": "18e4f2a3b1c9d076",
  "enviado": true,
  "timestamp": "2026-03-26T15:00:00Z"
}
```

Caso fallido (límite diario alcanzado):
```json
{
  "message_id": null,
  "enviado": false,
  "timestamp": "2026-03-26T15:00:00Z",
  "error": "Límite diario de 30 emails alcanzado. Próximo envío disponible mañana."
}
```

Caso fallido (error de red):
```json
{
  "message_id": null,
  "enviado": false,
  "timestamp": "2026-03-26T15:00:05Z",
  "error": "Error de conexión con la API de Gmail después de 2 intentos."
}
```
