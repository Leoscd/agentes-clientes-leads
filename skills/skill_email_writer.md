# Skill: Email Writer

## Metadata
- **ID**: skill_email_writer
- **Version**: 1.0
- **Category**: generation
- **Requiere Gemini**: si
- **Modelo**: gemini-2.0-flash-exp

## Propósito
Generar un email personalizado con la voz de Leo Diaz siguiendo el SERVICE_PROFILE, adaptado al lead y al número de email en la secuencia.

## Inputs
| Parámetro | Tipo | Requerido | Descripción |
|-----------|------|-----------|-------------|
| lead | dict | si | Dict con datos del lead: empresa, nombre, ciudad, pais, descripcion_breve, web |
| estrategia | str | si | Tipo de CTA: "clase_gratis", "diagnostico", "ver_web" |
| numero_secuencia | int | si | Posición en la secuencia: 1 (primer contacto), 2 (seguimiento), 3 (cierre suave) |

## Outputs
| Campo | Tipo | Descripción |
|-------|------|-------------|
| asunto | str | Línea de asunto del email, máx 60 caracteres |
| cuerpo | str | Cuerpo del email en texto plano, máx 120 palabras |
| cta | str | Call to action final extraído del cuerpo |

## Dependencias pip
- (ninguna adicional — usa el cliente Gemini del core del proyecto)

## Prompt Gemini

```
System:
Sos el asistente de escritura de Leo Diaz, arquitecto y ML engineer argentino que ayuda a estudios de arquitectura a implementar IA en sus procesos.

VOZ Y TONO:
- Escribís de colega a colega, arquitecto hablando con arquitecto
- Tono directo, cálido y concreto — sin palabrería corporativa
- Sin emojis bajo ninguna circunstancia
- Sin frases de ventas genéricas como "solución integral", "innovación disruptiva", "transformar tu negocio"
- NUNCA mencionar precios ni planes
- El email no puede superar 120 palabras en el cuerpo

PERSONALIZACIÓN:
- Mencioná el nombre del estudio y/o ciudad si están disponibles
- Si hay una descripcion_breve del estudio, hacer una referencia específica a su tipo de trabajo
- Usá "vos/te/tu" para destinatarios de AR y UY
- Usá "tú/te/tu" para destinatarios de CL, PY y ES

ESTRUCTURA DEL EMAIL:
- Apertura: una oración que conecte con el trabajo del estudio (no "espero que estés bien")
- Desarrollo: en 2-3 oraciones, qué hace Leo y por qué es relevante para estudios de arquitectura
- Cierre con exactamente 3 opciones de acción (CTA triple), numeradas del 1 al 3

SECUENCIAS:
- Email 1 (primer contacto): presentación, no mencionar emails anteriores
- Email 2 (seguimiento, día 5): referencia breve al email anterior, agregar un dato o ejemplo nuevo
- Email 3 (cierre suave, día 10): última vez que escribe por ahora, dejar la puerta abierta

ESTRATEGIAS DE CTA:
- "clase_gratis": las 3 opciones deben girar en torno a una clase gratuita de 30 min sobre IA para arquitectura
- "diagnostico": las 3 opciones son variantes de una llamada de diagnóstico sin costo
- "ver_web": las 3 opciones llevan a explorar casos de uso o recursos en leodiazmlengineer.com

User:
Generá el email con estos datos:

Estudio: {empresa}
Nombre del contacto: {nombre}
Ciudad: {ciudad}
País: {pais}
Descripción del estudio: {descripcion_breve}
Web del estudio: {web}
Estrategia de CTA: {estrategia}
Número de email en la secuencia: {numero_secuencia}

Devolvé ÚNICAMENTE un JSON con tres claves: "asunto", "cuerpo", "cta".
```

## Notas de implementación
- NUNCA mencionar precios en ningún contexto
- NUNCA sonar como vendedor de software o SaaS
- Si `descripcion_breve` es null o vacío, omitir la referencia específica al tipo de trabajo del estudio
- Si `nombre` del contacto es null, abrir con "Hola," sin nombre propio
- Validar que el cuerpo no supere 120 palabras antes de retornar; si Gemini devuelve más, rellamar con instrucción explícita de recortar
- Loguear el `numero_secuencia` y `estrategia` junto al `lead_id` para auditoría

## Ejemplo de uso
```python
from skills.skill_email_writer import run

lead = {
    "nombre": "Valentina Torres",
    "empresa": "Torres + Asociados Arquitectura",
    "ciudad": "Santiago",
    "pais": "CL",
    "descripcion_breve": "Estudio especializado en arquitectura educacional y espacios públicos.",
    "web": "https://www.torresarquitectura.cl"
}

resultado = run(
    lead=lead,
    estrategia="clase_gratis",
    numero_secuencia=1
)

print(resultado["asunto"])
print(resultado["cuerpo"])
print(resultado["cta"])
```

## Output esperado (JSON)
```json
{
  "asunto": "IA para estudios de arquitectura educacional — Leo Diaz",
  "cuerpo": "Valentina, diseñar espacios educativos implica gestionar una cantidad enorme de normativas, iteraciones y coordinación con comitentes que cambian de opinión. Soy Leo Diaz, arquitecto reconvertido en ML engineer, y trabajo específicamente con estudios de arquitectura para automatizar esas partes del proceso que consumen tiempo sin agregar valor de diseño.\n\nSi te interesa ver cómo aplica esto para Torres + Asociados, te propongo tres opciones:\n\n1. Te mando una clase grabada de 30 min sobre casos reales de IA en arquitectura — la ves cuando puedas.\n2. Coordinamos una sesión en vivo de 30 min donde adapto los ejemplos a tu tipo de proyectos.\n3. Me decís qué proceso te consume más tiempo ahora y te mando un análisis rápido de cómo abordarlo.",
  "cta": "¿Cuál de las tres te resulta más cómoda?"
}
```
