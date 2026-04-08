import re
import io
import logging
import requests
from bs4 import BeautifulSoup
from groq import Groq
import config

logger = logging.getLogger(__name__)
groq_client = Groq(api_key=config.GROQ_API_KEY)

URL_PATTERN = re.compile(r'https?://[^\s]+')


def detect_type(message) -> str:
    """Detecta el tipo de contenido del mensaje de Telegram."""
    if message.voice or message.audio:
        return "audio"
    if message.photo:
        return "image"
    if message.document:
        return "document"
    text = message.text or message.caption or ""
    if URL_PATTERN.search(text):
        return "link"
    return "text"


def _llm_process(system_prompt: str, user_content: str) -> str:
    response = groq_client.chat.completions.create(
        model="llama-3.1-70b-versatile",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        temperature=0.4,
        max_tokens=400,
    )
    return response.choices[0].message.content.strip()


def process_link(url: str) -> dict:
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; CerebroBot/1.0)"}
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        title = ""
        if soup.title:
            title = soup.title.string or ""

        description = ""
        meta = soup.find("meta", attrs={"name": "description"}) or \
               soup.find("meta", attrs={"property": "og:description"})
        if meta:
            description = meta.get("content", "")

        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and not title:
            title = og_title.get("content", "")

        raw_text = f"URL: {url}\nTítulo: {title}\nDescripción: {description}"

        system = (
            "Eres un asistente de productividad para personas con TDAH. "
            "Analiza el contenido y responde en JSON estricto con estas claves: "
            "\"resumen\" (1-2 frases sobre qué es), "
            "\"para_que\" (para qué sirve o por qué podría importar), "
            "\"accion\" (1 acción concreta y pequeña, máximo 1 frase). "
            "Sin emojis excesivos. Tono neutro y directo. Solo JSON."
        )
        result = _llm_process(system, raw_text)
        return _parse_json_safe(result, url=url)

    except Exception as e:
        logger.warning(f"Error procesando link {url}: {e}")
        return _fallback_link(url)


def process_audio(file_bytes: bytes, file_name: str = "audio.ogg") -> dict:
    try:
        transcription = groq_client.audio.transcriptions.create(
            file=(file_name, io.BytesIO(file_bytes)),
            model="whisper-large-v3",
            language="es",
        )
        text = transcription.text.strip()

        system = (
            "Eres un asistente de productividad para personas con TDAH. "
            "Analiza esta nota de voz transcrita y responde en JSON estricto con estas claves: "
            "\"resumen\" (1-2 frases resumiendo la idea principal), "
            "\"para_que\" (contexto o utilidad de esta nota), "
            "\"accion\" (1 acción concreta y pequeña, máximo 1 frase). "
            "Tono neutro, sin presión. Solo JSON."
        )
        result = _llm_process(system, f"Nota de voz: {text}")
        parsed = _parse_json_safe(result)
        parsed["transcripcion"] = text
        return parsed

    except Exception as e:
        logger.warning(f"Error procesando audio: {e}")
        return {"resumen": "Nota de voz guardada.", "para_que": "Revísala cuando tengas un momento.", "accion": "Escucha la nota y decide si requiere algo concreto."}


def process_text(text: str) -> dict:
    try:
        system = (
            "Eres un asistente de productividad para personas con TDAH. "
            "Analiza este texto y responde en JSON estricto con estas claves: "
            "\"resumen\" (1-2 frases sobre la idea o intención principal), "
            "\"para_que\" (contexto o utilidad), "
            "\"accion\" (1 acción concreta y pequeña, máximo 1 frase). "
            "Tono neutro, directo, sin presión. Solo JSON."
        )
        result = _llm_process(system, text)
        return _parse_json_safe(result)

    except Exception as e:
        logger.warning(f"Error procesando texto: {e}")
        return {"resumen": text[:200], "para_que": "Nota guardada para revisión.", "accion": "Lee la nota y decide si requiere acción."}


def process_image(caption: str = "") -> dict:
    base = caption or "imagen sin descripción"
    try:
        system = (
            "Eres un asistente de productividad para personas con TDAH. "
            "El usuario envió una imagen. Solo tienes el pie de foto (si existe). "
            "Responde en JSON estricto con estas claves: "
            "\"resumen\", \"para_que\", \"accion\". "
            "Tono neutro. Solo JSON."
        )
        result = _llm_process(system, f"Pie de foto o contexto: {base}")
        return _parse_json_safe(result)
    except Exception:
        return {"resumen": "Imagen guardada.", "para_que": "Revísala cuando tengas un momento.", "accion": "Mira la imagen y decide qué hacer con ella."}


def process_document(file_name: str, caption: str = "") -> dict:
    context = f"Archivo: {file_name}. Contexto adicional: {caption or 'ninguno'}"
    try:
        system = (
            "Eres un asistente de productividad para personas con TDAH. "
            "El usuario guardó un documento. Responde en JSON estricto con estas claves: "
            "\"resumen\", \"para_que\", \"accion\". Tono neutro. Solo JSON."
        )
        result = _llm_process(system, context)
        return _parse_json_safe(result)
    except Exception:
        return {"resumen": f"Documento '{file_name}' guardado.", "para_que": "Pendiente de revisión.", "accion": "Abre el documento y decide si requiere algo."}


def _parse_json_safe(text: str, **fallback_kwargs) -> dict:
    import json
    try:
        # Extraer bloque JSON si viene con markdown
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            return json.loads(match.group())
    except Exception:
        pass
    return {
        "resumen": fallback_kwargs.get("url", text[:150]),
        "para_que": "Guardado para revisión.",
        "accion": "Revisa este item cuando tengas un momento libre.",
    }


def _fallback_link(url: str) -> dict:
    return {
        "resumen": f"Link guardado: {url[:80]}",
        "para_que": "Pendiente de revisar.",
        "accion": "Abre el link y decide si vale la pena dedicarle tiempo.",
    }
