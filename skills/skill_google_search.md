# Skill: Google Search Lead Finder

## Metadata
- **ID**: skill_google_search
- **Version**: 1.0
- **Category**: scraping
- **Requiere Gemini**: no
- **Modelo**: ninguno

## Propósito
Buscar estudios de arquitectura en Google por país y devolver una lista de leads con nombre, web y ubicación.

## Inputs
| Parámetro | Tipo | Requerido | Descripción |
|-----------|------|-----------|-------------|
| query | str | si | Término de búsqueda, ej: "estudio de arquitectura Buenos Aires" |
| pais | str | si | Código de país: AR, CL, UY, PY, ES |
| max_results | int | no | Cantidad máxima de resultados (default: 20) |

## Outputs
| Campo | Tipo | Descripción |
|-------|------|-------------|
| leads | list | Lista de dicts con nombre, web, descripcion, pais |
| fuente | str | Siempre "Google" |
| total | int | Cantidad de leads encontrados |

## Dependencias pip
- googlesearch-python
- httpx
- beautifulsoup4

## Notas de implementación
- Esperar mínimo 2 segundos entre cada request para evitar bloqueos de Google
- Construir queries combinando el término base con la ciudad/país, ej: "estudio de arquitectura Santiago", "arquitectos Uruguay", "architectural studio Madrid"
- Filtrar resultados que no tengan dominio web válido
- Evitar duplicados por dominio
- El campo `pais` en el output debe usar el código ISO recibido como input (AR, CL, UY, PY, ES)
- Si `max_results` no se provee, usar 20 por defecto
- Usar `tld` y `lang` de googlesearch-python según el país: AR→com.ar/es, CL→cl/es, UY→com.uy/es, PY→com.py/es, ES→es/es

## Ejemplo de uso
```python
from skills.skill_google_search import run

resultado = run(
    query="estudio de arquitectura",
    pais="AR",
    max_results=10
)

print(resultado["total"])
# 10

for lead in resultado["leads"]:
    print(lead["nombre"], lead["web"])
```

## Output esperado (JSON)
```json
{
  "fuente": "Google",
  "total": 3,
  "leads": [
    {
      "nombre": "Estudio Borrachia Arquitectos",
      "web": "https://www.borrachia.com.ar",
      "descripcion": "Estudio de arquitectura con sede en Buenos Aires, especializado en diseño residencial y corporativo.",
      "pais": "AR"
    },
    {
      "nombre": "BMA Arquitectos",
      "web": "https://www.bma.com.ar",
      "descripcion": "Proyectos de arquitectura sustentable en Argentina.",
      "pais": "AR"
    },
    {
      "nombre": "Urgell Penedo Urgell",
      "web": "https://www.upuarquitectos.com.ar",
      "descripcion": "Estudio de arquitectura e interiorismo en Buenos Aires.",
      "pais": "AR"
    }
  ]
}
```
