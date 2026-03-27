"""
agente_b_scripts.py
Meta-agente que lee archivos .md de skills y genera código Python de agentes de producción.

Uso:
    python dev_agents/agente_b_scripts.py \
        --skills skills/skill_google_search.md skills/skill_instagram_scrape.md \
        --output agents/scraper.py
"""

import os
import sys
import re
import ast
import asyncio
import argparse
from pathlib import Path
import google.generativeai as genai
from dotenv import load_dotenv

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

ROOT = Path(__file__).parent.parent
AGENTS_DIR = ROOT / "agents"
REQUIREMENTS_PATH = ROOT / "requirements.txt"
BASE_AGENT_PATH = AGENTS_DIR / "base_agent.py"


def parse_skill_md(path: Path) -> dict:
    """
    Parsea un .md de skill extrayendo las secciones relevantes por encabezados ##.
    Retorna dict con claves: title, metadata, proposito, inputs, outputs,
    dependencias, prompt_gemini, notas, ejemplo, output_esperado.
    """
    content = path.read_text(encoding="utf-8")

    # Dividir en secciones por encabezados ## (no captura #)
    sections = re.split(r"^(#{1,3} .+)$", content, flags=re.MULTILINE)

    result = {
        "raw": content,
        "title": "",
        "metadata": "",
        "proposito": "",
        "inputs": "",
        "outputs": "",
        "dependencias": [],
        "prompt_gemini": "",
        "notas": "",
        "ejemplo": "",
        "output_esperado": "",
        "filename": path.stem,
    }

    # Extraer título (primer # ...)
    title_match = re.match(r"^# (.+)$", content, re.MULTILINE)
    if title_match:
        result["title"] = title_match.group(1).strip()

    # Mapear encabezados a claves del dict
    section_map = {
        "metadata": "metadata",
        "propósito": "proposito",
        "proposito": "proposito",
        "inputs": "inputs",
        "outputs": "outputs",
        "dependencias pip": "dependencias_raw",
        "prompt gemini": "prompt_gemini",
        "notas de implementación": "notas",
        "notas de implementacion": "notas",
        "ejemplo de uso": "ejemplo",
        "output esperado": "output_esperado",
    }

    i = 0
    while i < len(sections):
        part = sections[i].strip()
        if part.startswith("#"):
            heading_text = re.sub(r"^#{1,3}\s+", "", part).strip().lower()
            body = sections[i + 1].strip() if i + 1 < len(sections) else ""
            for key_pattern, dict_key in section_map.items():
                if key_pattern in heading_text:
                    result[dict_key] = body
                    break
            i += 2
        else:
            i += 1

    # Parsear dependencias pip desde la lista markdown
    if "dependencias_raw" in result:
        deps_raw = result.pop("dependencias_raw")
        result["dependencias"] = [
            re.sub(r"^[-*]\s+", "", line).strip()
            for line in deps_raw.splitlines()
            if re.match(r"^[-*]\s+\S", line)
        ]
    else:
        result.pop("dependencias_raw", None)

    return result


def read_base_agent() -> str:
    return BASE_AGENT_PATH.read_text(encoding="utf-8")


def read_requirements() -> list[str]:
    if not REQUIREMENTS_PATH.exists():
        return []
    lines = REQUIREMENTS_PATH.read_text(encoding="utf-8").splitlines()
    # Extraer solo el nombre del paquete (sin versión) para comparar
    pkgs = []
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#"):
            pkg = re.split(r"[>=<!=~]", line)[0].strip().lower()
            pkgs.append(pkg)
    return pkgs


def update_requirements(new_deps: list[str]):
    """Agrega al requirements.txt las dependencias que no estén ya listadas."""
    if not new_deps:
        return

    existing_lower = read_requirements()
    to_add = [d for d in new_deps if d.lower() not in existing_lower]

    if not to_add:
        return

    content = REQUIREMENTS_PATH.read_text(encoding="utf-8") if REQUIREMENTS_PATH.exists() else ""
    if content and not content.endswith("\n"):
        content += "\n"

    content += "\n# Agregado por agente_b_scripts\n"
    for dep in to_add:
        content += f"{dep}\n"

    REQUIREMENTS_PATH.write_text(content, encoding="utf-8")
    print(f"requirements.txt actualizado con: {', '.join(to_add)}")


async def generate_agent_code(skills_data: list[dict], agent_name: str, output_path: Path) -> str:
    """Llama a Gemini para generar el código Python del agente."""
    model = genai.GenerativeModel("gemini-2.0-flash-exp")

    base_agent_code = read_base_agent()

    # Construir contexto de skills
    skills_context = ""
    for i, sk in enumerate(skills_data, 1):
        skills_context += f"""
--- SKILL {i}: {sk['title']} ({sk['filename']}) ---
PROPÓSITO: {sk['proposito']}

INPUTS:
{sk['inputs']}

OUTPUTS:
{sk['outputs']}

DEPENDENCIAS: {', '.join(sk['dependencias']) if sk['dependencias'] else 'ninguna'}

PROMPT GEMINI (si aplica):
{sk['prompt_gemini'] or 'N/A'}

NOTAS DE IMPLEMENTACIÓN:
{sk['notas']}

EJEMPLO DE USO:
{sk['ejemplo']}
"""

    class_name = "".join(word.capitalize() for word in re.split(r"[_\-]", agent_name))
    if not class_name.endswith("Agent"):
        class_name += "Agent"

    prompt = f"""Sos un experto en Python async. Generá el archivo Python completo de un agente de producción.

BASE AGENT (heredar de esta clase):
```python
{base_agent_code}
```

SKILLS A IMPLEMENTAR:
{skills_context}

NOMBRE DEL ARCHIVO: {output_path.name}
NOMBRE DE LA CLASE: {class_name}

REQUISITOS DEL CÓDIGO GENERADO:
1. Heredar de BaseAgent: `from agents.base_agent import BaseAgent`
2. Definir `name = "{agent_name}"` en la clase
3. Implementar el método `async def run(self, command: AgentCommand) -> AgentResult`
4. Para cada skill, crear un método privado async `_run_[skill_id](self, ...)` que implemente la lógica
5. Usar `await self.log(...)` para logging y `await self.set_active()` / `await self.set_inactive()` correctamente
6. Manejar excepciones con try/except y llamar `await self.set_error(str(e))` ante fallas
7. Retornar siempre un AgentResult(success=..., message=..., data=...)
8. Los imports deben ser limpios, sin imports no usados
9. Código completamente async
10. Comentarios solo donde la lógica no es obvia

Respondé SOLO con el código Python, sin ningún texto adicional antes ni después.
No uses bloques ```python ... ```, solo el código crudo.
"""

    response = model.generate_content(prompt)
    return response.text.strip()


def validate_python_syntax(code: str) -> tuple[bool, str]:
    """Valida sintaxis Python con ast.parse(). Retorna (ok, error_msg)."""
    try:
        ast.parse(code)
        return True, ""
    except SyntaxError as e:
        return False, f"SyntaxError en línea {e.lineno}: {e.msg}\n  {e.text}"


async def fix_syntax_error(code: str, error: str) -> str:
    """Pide a Gemini que corrija el error de sintaxis."""
    model = genai.GenerativeModel("gemini-2.0-flash-exp")

    prompt = f"""El siguiente código Python tiene un error de sintaxis:

ERROR:
{error}

CÓDIGO CON ERROR:
{code}

Corregí SOLO el error de sintaxis sin cambiar la lógica del código.
Respondé SOLO con el código Python corregido, sin texto adicional ni bloques ```.
"""
    response = model.generate_content(prompt)
    return response.text.strip()


async def run(skill_paths: list[str], output_path: str):
    output = Path(output_path)
    if not output.is_absolute():
        output = ROOT / output_path

    # Asegurar que el directorio de salida existe
    output.parent.mkdir(parents=True, exist_ok=True)

    agent_name = output.stem  # ej: "scraper" de "scraper.py"

    print(f"\nGenerando agente: {agent_name}")
    print(f"Skills a procesar: {len(skill_paths)}")

    # Parsear todos los .md de skills
    skills_data = []
    all_deps = []
    for sp in skill_paths:
        p = Path(sp) if Path(sp).is_absolute() else ROOT / sp
        if not p.exists():
            print(f"ADVERTENCIA: skill no encontrado: {p}")
            continue
        print(f"  Parseando {p.name}...")
        data = parse_skill_md(p)
        skills_data.append(data)
        all_deps.extend(data["dependencias"])

    if not skills_data:
        print("Error: no se encontró ningún skill válido.")
        sys.exit(1)

    print(f"Llamando a Gemini para generar {output.name}...")
    code = await generate_agent_code(skills_data, agent_name, output)

    # Limpiar posibles bloques ``` que Gemini pueda incluir
    code = re.sub(r"^```python\s*\n", "", code)
    code = re.sub(r"\n```\s*$", "", code)
    code = code.strip()

    # Validar sintaxis — hasta 2 reintentos
    valid, error = validate_python_syntax(code)
    if not valid:
        print(f"Error de sintaxis detectado: {error}")
        print("Corrigiendo con Gemini (intento 2/2)...")
        code = await fix_syntax_error(code, error)
        code = re.sub(r"^```python\s*\n", "", code)
        code = re.sub(r"\n```\s*$", "", code)
        code = code.strip()

        valid, error = validate_python_syntax(code)
        if not valid:
            print(f"ADVERTENCIA: Sintaxis aún inválida tras 2 intentos: {error}")
            print("Guardando de todas formas. Revisá manualmente.")
        else:
            print("Sintaxis OK tras corrección.")
    else:
        print("Sintaxis Python válida.")

    output.write_text(code, encoding="utf-8")
    print(f"\nAgente guardado en: {output}")

    # Actualizar requirements.txt con dependencias nuevas
    update_requirements(list(set(all_deps)))

    return str(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Genera un agente Python a partir de skills .md"
    )
    parser.add_argument(
        "--skills",
        nargs="+",
        required=True,
        metavar="SKILL_PATH",
        help="Rutas a los archivos .md de skills",
    )
    parser.add_argument(
        "--output",
        required=True,
        metavar="OUTPUT_PATH",
        help="Ruta del archivo .py a generar (ej: agents/scraper.py)",
    )
    args = parser.parse_args()

    asyncio.run(run(args.skills, args.output))
