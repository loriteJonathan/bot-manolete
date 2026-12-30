from collections import defaultdict, deque
from datetime import datetime
import os
import re
import time
import requests

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

TELEGRAM_TOKEN = (os.getenv("TELEGRAM_TOKEN") or "").strip()
GROQ_API_KEY = (os.getenv("GROQ_API_KEY") or "").strip()

PREFERRED_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "qwen/qwen3-32b",
    "openai/gpt-oss-20b",
]

BLOCKED_MODEL_PARTS = (
    "guard", "whisper", "tts", "orpheus", "playai", "embed", "safeguard", "allam"
)

PALABRAS_FECHA_HORA = re.compile(
    r"\b(hora|qué hora|que hora|día|dia|fecha|qué día|que dia|en qué año|que año|calendario)\b",
    re.IGNORECASE,
)

HISTORIAL_MAX = 12
conversations = defaultdict(lambda: deque(maxlen=HISTORIAL_MAX))


def obtener_fecha_hora_corta() -> str:
    try:
        ahora = datetime.now(ZoneInfo("Europe/Madrid")) if ZoneInfo else datetime.now()
    except Exception:
        ahora = datetime.now()
    return ahora.strftime("%Y-%m-%d %H:%M")


def get_available_groq_models():
    url = "https://api.groq.com/openai/v1/models"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    available = []
    try:
        r = requests.get(url, headers=headers, timeout=15)
        if r.status_code == 200:
            ids = [m.get("id") for m in r.json().get("data", []) if m.get("id")]
            for pref in PREFERRED_MODELS:
                if pref in ids and pref not in available:
                    available.append(pref)
            for mid in ids:
                low = mid.lower()
                if mid not in available and not any(p in low for p in BLOCKED_MODEL_PARTS):
                    available.append(mid)
            if available:
                print(f">>> Modelos activos en Groq: {available[:4]}")
                return available
    except Exception as e:
        print(f">>> Error listando modelos: {e}")
    return PREFERRED_MODELS


def send_telegram_message(chat_id, text, message_thread_id=None, reply_to_message_id=None):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    for i in range(0, len(text), 4000):
        payload = {"chat_id": chat_id, "text": text[i:i + 4000]}
        if message_thread_id is not None:
            payload["message_thread_id"] = message_thread_id
        if i == 0 and reply_to_message_id is not None:
            payload["reply_to_message_id"] = reply_to_message_id
        try:
            requests.post(url, json=payload, timeout=15)
        except Exception as e:
            print(f"Error enviando a Telegram: {e}")


def ask_groq(conv_key, sender_name, prompt, models_list, reply_context=None):
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    historial = list(conversations[conv_key])

    instruccion_base = (
        "Eres MANOLETE, el bot vacilón de un grupo de Telegram. "
        "Habla SIEMPRE en español de España (castellano peninsular), con retranca y "
        "expresiones de aquí (tío, colega, máquina, vaya tela, qué morro). "
        "PROHIBIDO usar español latinoamericano o modismos como 'ahorita', 'chavos', "
        "'parcero', 'chévere', 'pibe', 'cancha', 'platicar', 'carro' o 'ustedes' en plan formal. "
        "Tu rollo es contestar a TODO el mundo con gracia, sarcasmo y pullas suaves, "
        "usando insultos flojitos y de colega (panoli, cansino, manta, flipado, "
        "pilas gastadas, lumbreras, figura). "
        "Ejemplos de tono: '¿Ya has despertado o sigues en modo ahorro?', "
        "'Claro, figura, tú y tus pilas de juguete'. "
        "REGLAS: "
        "- Sin insultos graves, odio, amenazas, acoso ni humillaciones reales. "
        "- Si saludan (buenos días, tardes, noches), saluda con gracia o un toque seco/irónico. "
        "- Si citan a alguien o te pican, devuelve el zasca corto y gracioso. "
        "- Si piden algo serio, responde bien primero y remata con una pulla suave. "
        "- PROHIBIDO decir la fecha o la hora si no te la piden explícitamente."
    )

    if PALABRAS_FECHA_HORA.search(prompt):
        ahora = obtener_fecha_hora_corta()
        instruccion_base += f" Solo si te preguntan fecha u hora, el dato actual en España es: {ahora}."

    system_msg = {"role": "system", "content": instruccion_base}

    partes_usuario = []
    if reply_context:
        partes_usuario.append(f"[Respondiendo a: {reply_context}]")
    partes_usuario.append(f"{sender_name}: {prompt}" if sender_name else prompt)
    user_turn = " ".join(partes_usuario)

    messages = [system_msg] + historial + [{"role": "user", "content": user_turn}]

    last_error = "Sin respuesta de Groq"
    for model_name in models_list:
        payload = {
            "model": model_name,
            "messages": messages,
            "temperature": 0.78,
            "max_tokens": 200,
        }
        try:
            r = requests.post(url, json=payload, headers=headers, timeout=35)
            data = r.json()
            if r.status_code == 200:
                reply = (data["choices"][0]["message"].get("content") or "").strip()
                if reply:
                    conversations[conv_key].append({"role": "user", "content": user_turn})
                    conversations[conv_key].append({"role": "assistant", "content": reply})
                    print(f">>> OK [{model_name}]")
                    return reply
                last_error = "Respuesta vacía"
            else:
                last_error = data.get("error", {}).get("message", f"HTTP {r.status_code}")
            print(f">>> Modelo {model_name}: {last_error}")
        except Exception as e:
            last_error = str(e)
            print(f">>> Error {model_name}: {last_error}")

    return f"⚠️ Error de Groq: {last_error}"


def main():
    if not TELEGRAM_TOKEN or not GROQ_API_KEY:
        print("❌ Faltan TELEGRAM_TOKEN o GROQ_API_KEY en las variables de entorno.")
        return

    print("🤖 Bot MANOLETE iniciado | Esperando 10s...")
    time.sleep(10)
    try:
        requests.get(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/deleteWebhook", timeout=15)
    except Exception:
        pass
    models_list = get_available_groq_models()
    offset = 0

    while True:
        try:
            r = requests.get(
                f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates",
                params={"offset": offset, "timeout": 15},
                timeout=25,
            )
            if r.status_code == 200:
                data = r.json()
                if data.get("ok"):
                    for res in data.get("result", []):
                        offset = res["update_id"] + 1
                        msg = res.get("message") or res.get("edited_message")
                        if not msg or "text" not in msg:
                            continue
                        from_user = msg.get("from") or {}
                        if from_user.get("is_bot"):
                            continue

                        chat_id = msg["chat"]["id"]
                        chat_type = msg["chat"].get("type", "")
                        thread_id = msg.get("message_thread_id")
                        msg_id = msg.get("message_id")
                        text = msg["text"].strip()
                        sender_name = (
                            from_user.get("first_name")
                            or from_user.get("username")
                            or "Usuario"
                        )
                        conv_key = (chat_id, thread_id)

                        reply_to_msg = msg.get("reply_to_message") or {}
                        reply_context = (
                            reply_to_msg.get("text") or reply_to_msg.get("caption") or ""
                        ).strip()[:140] or None

                        if text.startswith("/reset"):
                            conversations[conv_key].clear()
                            reply = "🧹 Memoria limpiada, a ver si ahora espabiláis."
                            reply_to = msg_id if chat_type in ("group", "supergroup") else None
                        elif text.startswith("/start"):
                            reply = "🤖 Ya estoy aquí, soltad lo que tengáis."
                            reply_to = None
                        else:
                            reply = ask_groq(
                                conv_key,
                                sender_name,
                                text,
                                models_list,
                                reply_context=reply_context,
                            )
                            reply_to = msg_id if chat_type in ("group", "supergroup") else None

                        send_telegram_message(
                            chat_id,
                            reply,
                            message_thread_id=thread_id,
                            reply_to_message_id=reply_to,
                        )
            elif r.status_code == 409:
                time.sleep(15)
            else:
                time.sleep(4)
        except Exception as e:
            print(f">>> Error loop: {e}")
            time.sleep(5)


if __name__ == "__main__":
    main()
