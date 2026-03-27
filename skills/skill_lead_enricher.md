# Skill: Lead Enricher

## Metadata
- **ID**: skill_lead_enricher
- **Version**: 1.0
- **Category**: enrichment
- **Requiere Gemini**: si
- **Modelo**: gemini-2.0-flash-exp

## Propósito
Visitar el sitio web de un lead y completar sus datos faltantes (email, teléfono, nombre del responsable) usando Gemini para parsear el HTML.

## Inputs
| Parámetro | Tipo | Requerido | Descripción |
|-----------|------|-----------|-------------|
| lead | dict | si | Dict con al menos: nombre (str), empresa (str), web (str) |
| timeout | int | no | Segundos máximos para la request HTTP (default: 10) |

## Outputs
| Campo | Tipo | Descripción |
|-------|------|-------------|
| lead_enriquecido | dict | Lead original con campos nuevos agregados |
| campos_encontrados | list | Lista de strings con los campos que se pudieron completar |

## Dependencias pip
- httpx
- beautifulsoup4

## Prompt Gemini

```
System:
Sos un extractor de datos de contacto para estudios de arquitectura.
Dado el HTML de un sitio web, extraé la siguiente información si está disponible:
- email: dirección de correo electrónico de contacto del estudio
- telefono: número de teléfono (incluir código de país si está presente)
- responsable: nombre del arquitecto o director del estudio (solo si aparece explícitamente como tal)
- ciudad: ciudad donde opera el estudio
- descripcion_breve: en una oración, qué tipo de proyectos hace el estudio

Devolvé ÚNICAMENTE un JSON válido con esas claves. Si un campo no se encuentra, usar null.
No inventes datos. Solo extrae lo que esté en el HTML.

User:
Sitio web: {web}

HTML (puede estar truncado):
{html_truncado}
```

## Notas de implementación
- Truncar el HTML a los primeros 8000 caracteres antes de enviarlo a Gemini para no exceder el contexto
- Antes de truncar, priorizar extraer el texto de etiquetas: `<a href="mailto:...">`, `<footer>`, secciones con id/class que contengan "contact", "about", "equipo", "nosotros"
- Si la web no carga (timeout, 404, etc.), devolver el lead original sin modificaciones y `campos_encontrados: []`
- Agregar al lead enriquecido el campo `enriquecido_en` con el timestamp ISO de cuándo se procesó
- Nunca sobreescribir un campo que ya venía con valor en el lead original

## Ejemplo de uso
```python
from skills.skill_lead_enricher import run

lead = {
    "nombre": "Ariel Behrens",
    "empresa": "Behrens Arquitectos",
    "web": "https://www.behrensarquitectos.com.ar",
    "pais": "AR"
}

resultado = run(lead=lead, timeout=10)

print(resultado["campos_encontrados"])
# ["email", "telefono", "ciudad"]

print(resultado["lead_enriquecido"]["email"])
# ariel@behrensarquitectos.com.ar
```

## Output esperado (JSON)
```json
{
  "campos_encontrados": ["email", "telefono", "ciudad", "descripcion_breve"],
  "lead_enriquecido": {
    "nombre": "Ariel Behrens",
    "empresa": "Behrens Arquitectos",
    "web": "https://www.behrensarquitectos.com.ar",
    "pais": "AR",
    "email": "contacto@behrensarquitectos.com.ar",
    "telefono": "+54 11 4832-7761",
    "responsable": null,
    "ciudad": "Buenos Aires",
    "descripcion_breve": "Estudio especializado en arquitectura residencial de alta gama y proyectos de renovación urbana.",
    "enriquecido_en": "2026-03-26T14:32:00Z"
  }
}
```
