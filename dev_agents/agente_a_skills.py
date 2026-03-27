"""
agente_a_skills.py
Meta-agente que genera archivos .md de skills a partir de una descripción en lenguaje natural.

Uso:
    python dev_agents/agente_a_skills.py "descripción del skill en lenguaje natural"
"""

import os
import sys
import re
import asyncio
from pathlib import Path
import google.generativeai as genai
from dotenv import load_dotenv

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

# Rutas base relativas al root del proyecto
ROOT = Path(__file__).parent.parent
SKILLS_DIR = ROOT / "skills"
TEMPLATE_PATH = SKILLS_DIR / "_template.md"
SERVICE_PROFILE_PATH = ROOT / "SERVICE_PROFILE.md"

# Secciones obligatorias que debe tener cada skill .md
REQUIRED_SECTIONS = [
    "## Metadata",
    "## Propósito",
    "## Inputs",
    "## Outputs",
    "## Dependencias pip",
    "## Notas de implementación",
    "## Ejemplo de uso",
    "## Output esperado",
]


def load_file(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Archivo no encontrado: {path}")
    return path.read_text(encoding="utf-8")


def validate_sections(content: str) -> list[str]:
    """Retorna lista de secciones faltantes."""
    missing = []
    for section in REQUIRED_SECTIONS:
        # Buscar la sección ignorando variaciones menores de capitalización
        if not re.search(re.escape(section), content, re.IGNORECASE):
            missing.append(section)
    return missing


def derive_filename(content: str, description: str) -> str:
    """
    Extrae el ID del skill desde el .md generado o lo deriva de la descripción.
    Busca línea: - **ID**: skill_nombre_del_skill
    """
    match = re.search(r"\*\*ID\*\*:\s*(skill_[\w]+)", content)
    if match:
        return match.group(1)
    # Fallback: derivar de la descripción
    slug = re.sub(r"[^a-z0-9]+", "_", description.lower().strip())[:40].strip("_")
    return f"skill_{slug}"


async def generate_skill_md(description: str) -> str:
    template = load_file(TEMPLATE_PATH)
    service_profile = load_file(SERVICE_PROFILE_PATH)

    model = genai.GenerativeModel("gemini-2.0-flash-exp")

    system_prompt = f"""Sos un experto en documentación de skills de IA para un sistema SDR automatizado.
El sistema pertenece a Leo Diaz, arquitecto que vende servicios de IA a estudios de arquitectura.

CONTEXTO DEL NEGOCIO:
{service_profile}

TEMPLATE A SEGUIR (respeta EXACTAMENTE esta estructura de secciones):
{template}

REGLAS:
- Generá un archivo .md completo siguiendo el template al pie de la letra.
- Incluí TODAS las secciones: Metadata, Propósito, Inputs, Outputs, Dependencias pip, Notas de implementación, Ejemplo de uso, Output esperado (JSON).
- El campo **ID** en Metadata debe ser snake_case empezando con "skill_".
- El Ejemplo de uso debe mostrar código Python real con `from skills.[ID] import run`.
- El Output esperado debe ser JSON válido entre ```json ... ```.
- Respondé SOLO con el contenido del .md, sin texto adicional antes ni después.
"""

    user_prompt = f"Generá el skill .md para: {description}"

    response = model.generate_content(f"{system_prompt}\n\n{user_prompt}")
    return response.text.strip()


async def complete_missing_sections(content: str, missing: list[str]) -> str:
    """Segundo llamado a Gemini para completar secciones faltantes."""
    model = genai.GenerativeModel("gemini-2.0-flash-exp")

    template = load_file(TEMPLATE_PATH)

    prompt = f"""El siguiente archivo .md de skill está incompleto. Le faltan estas secciones: {', '.join(missing)}.

CONTENIDO ACTUAL:
{content}

TEMPLATE DE REFERENCIA PARA LAS SECCIONES FALTANTES:
{template}

TAREA: Devolvé el .md COMPLETO con todas las secciones agregadas correctamente.
No elimines ni modifiques el contenido existente. Solo agregá lo que falta.
Respondé SOLO con el .md completo, sin texto adicional.
"""

    response = model.generate_content(prompt)
    return response.text.strip()


async def run(description: str):
    print(f"\nGenerando skill para: '{description}'")
    print("Cargando template y perfil del servicio...")

    # Intento 1: generar el .md completo
    content = await generate_skill_md(description)

    missing = validate_sections(content)

    if missing:
        print(f"Secciones faltantes detectadas: {', '.join(missing)}")
        print("Solicitando completar a Gemini (intento 2/2)...")
        content = await complete_missing_sections(content, missing)
        missing = validate_sections(content)

    if missing:
        print(f"ADVERTENCIA: Aún faltan secciones tras 2 intentos: {', '.join(missing)}")
        print("Guardando de todas formas con las secciones disponibles.")
    else:
        print("Validación OK — todas las secciones presentes.")

    filename = derive_filename(content, description)
    output_path = SKILLS_DIR / f"{filename}.md"

    # Si el archivo ya existe, agregar sufijo numérico para no pisarlo
    if output_path.exists():
        i = 2
        while (SKILLS_DIR / f"{filename}_v{i}.md").exists():
            i += 1
        output_path = SKILLS_DIR / f"{filename}_v{i}.md"

    output_path.write_text(content, encoding="utf-8")
    print(f"\nSkill guardado en: {output_path}")
    return str(output_path)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python dev_agents/agente_a_skills.py \"descripción del skill\"")
        sys.exit(1)

    description = " ".join(sys.argv[1:])
    asyncio.run(run(description))
