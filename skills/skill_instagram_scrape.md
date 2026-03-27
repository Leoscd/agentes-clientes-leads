# Skill: Instagram Scraper

## Metadata
- **ID**: skill_instagram_scrape
- **Version**: 1.0
- **Category**: scraping
- **Requiere Gemini**: no
- **Modelo**: ninguno

## Propósito
Encontrar estudios de arquitectura en Instagram buscando por hashtag relacionado al país y extraer sus datos de perfil públicos sin requerir login.

## Inputs
| Parámetro | Tipo | Requerido | Descripción |
|-----------|------|-----------|-------------|
| hashtag | str | si | Hashtag a buscar sin el #, ej: "arquitecturaargentina" |
| pais | str | si | Código de país: AR, CL, UY, PY, ES |
| max_results | int | no | Cantidad máxima de perfiles a retornar (default: 20) |

## Outputs
| Campo | Tipo | Descripción |
|-------|------|-------------|
| leads | list | Lista de dicts con username, bio, web, seguidores, pais |
| fuente | str | Siempre "Instagram" |
| total | int | Cantidad de leads encontrados |

## Dependencias pip
- httpx
- beautifulsoup4

## Notas de implementación
- Solo acceder a datos públicos; no usar credenciales ni sesión
- Usar el endpoint público de hashtags: `https://www.instagram.com/explore/tags/{hashtag}/?__a=1&__d=dis`
- Filtrar perfiles que en su bio mencionen palabras clave: "arquitectura", "diseño", "studio", "arquitectos", "arq."
- Extraer el link de web del perfil si está disponible (campo `external_url`)
- Respetar rate limiting: máximo 1 request cada 3 segundos
- Hashtags recomendados por país:
  - AR: arquitecturaargentina, arquitectosbuenosaires, estudioarqar
  - CL: arquitecturachilena, arquitectossantiago, disenoarqcl
  - UY: arquitecturauruguay, arquitectosmontevideo
  - PY: arquitecturaparaguay, arquitectosasuncion
  - ES: arquitecturaespana, estudiosarquitecturamadrid, arquitectosbarcelona
- Si el perfil no tiene web en bio, igualmente incluirlo con `web: null`

## Ejemplo de uso
```python
from skills.skill_instagram_scrape import run

resultado = run(
    hashtag="arquitecturaargentina",
    pais="AR",
    max_results=5
)

print(resultado["fuente"])   # Instagram
print(resultado["total"])    # 5

for lead in resultado["leads"]:
    print(lead["username"], lead["web"])
```

## Output esperado (JSON)
```json
{
  "fuente": "Instagram",
  "total": 3,
  "leads": [
    {
      "username": "ggiarquitectura",
      "bio": "Estudio de arquitectura y diseño interior. Buenos Aires, Argentina.",
      "web": "https://www.ggiarquitectura.com",
      "seguidores": 4820,
      "pais": "AR"
    },
    {
      "username": "bak_arquitectos",
      "bio": "BAK arquitectos | Mar del Plata | Proyectos residenciales y culturales.",
      "web": "https://www.bakarquitectos.com.ar",
      "seguidores": 11300,
      "pais": "AR"
    },
    {
      "username": "studioroca_arq",
      "bio": "Arquitectura de interiores y reformas. CABA.",
      "web": null,
      "seguidores": 2150,
      "pais": "AR"
    }
  ]
}
```
