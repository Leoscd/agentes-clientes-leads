# Skill: Email Sequence Manager

## Metadata
- **ID**: skill_email_sequence
- **Version**: 1.0
- **Category**: classification
- **Requiere Gemini**: no
- **Modelo**: ninguno

## Propósito
Determinar qué email de la secuencia corresponde enviar a un lead según su historial, cuántos días esperar y si debe enviarse ahora.

## Inputs
| Parámetro | Tipo | Requerido | Descripción |
|-----------|------|-----------|-------------|
| lead_id | int | si | ID único del lead en la base de datos |
| historial_emails | list | si | Lista de dicts con los emails ya enviados al lead (puede ser lista vacía) |

## Outputs
| Campo | Tipo | Descripción |
|-------|------|-------------|
| numero_secuencia | int | Número del próximo email a enviar: 1, 2 o 3 |
| dias_esperar | int | Días a esperar antes de enviar (0 = enviar ahora) |
| debe_enviar | bool | True si corresponde enviar hoy, False si hay que esperar |

## Dependencias pip
- (ninguna adicional — lógica pura en Python estándar)

## Notas de implementación
- La secuencia tiene exactamente 3 emails:
  - Email 1: primer contacto — enviar si `historial_emails` está vacío
  - Email 2: seguimiento — enviar 5 días después del Email 1 (si no hubo respuesta)
  - Email 3: cierre suave — enviar 10 días después del Email 1 (5 días después del Email 2), si no hubo respuesta
- Si el lead ya recibió los 3 emails, `debe_enviar` debe ser False y `numero_secuencia` retorna 0 (secuencia completa)
- Si el lead respondió en cualquier punto (campo `respondio: true` en el historial), detener la secuencia automática: `debe_enviar: False`
- El campo `enviado_en` de cada email en el historial es un string ISO datetime; calcular diferencia en días respecto a `datetime.utcnow()`
- `dias_esperar` = 0 cuando `debe_enviar` es True
- No depende de Gemini: toda la lógica es determinista

## Ejemplo de uso
```python
from skills.skill_email_sequence import run
from datetime import datetime, timedelta

# Caso: lead recibió el email 1 hace 6 días, no respondió
historial = [
    {
        "numero_secuencia": 1,
        "enviado_en": (datetime.utcnow() - timedelta(days=6)).isoformat(),
        "respondio": False
    }
]

resultado = run(lead_id=42, historial_emails=historial)

print(resultado["numero_secuencia"])  # 2
print(resultado["debe_enviar"])       # True
print(resultado["dias_esperar"])      # 0
```

## Output esperado (JSON)

Escenario A — Lead nuevo, sin historial:
```json
{
  "numero_secuencia": 1,
  "dias_esperar": 0,
  "debe_enviar": true
}
```

Escenario B — Email 1 enviado hace 3 días, sin respuesta:
```json
{
  "numero_secuencia": 2,
  "dias_esperar": 2,
  "debe_enviar": false
}
```

Escenario C — Email 1 enviado hace 6 días, sin respuesta:
```json
{
  "numero_secuencia": 2,
  "dias_esperar": 0,
  "debe_enviar": true
}
```

Escenario D — Secuencia completa (3 emails enviados, sin respuesta):
```json
{
  "numero_secuencia": 0,
  "dias_esperar": 0,
  "debe_enviar": false
}
```

Escenario E — Lead respondió al Email 1:
```json
{
  "numero_secuencia": 0,
  "dias_esperar": 0,
  "debe_enviar": false
}
```
