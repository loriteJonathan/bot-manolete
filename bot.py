from collections import defaultdict, deque
from datetime import datetime
import os
import time
import requests

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

TELEGRAM_TOKEN = (
    os.getenv("TELEGRAM_TOKEN") or "2096960353:AAFVozuRfP-FBRaqovGF8DiFF6Dm3tMXYnY"
).strip()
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


def ask_groq(conv_key, sender_name, prompt, models_list):
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    ahora = obtener_fecha_hora_corta()
    historial = list(conversations[conv_key])

    system_msg = {
        "role": "system",
        "content": (
            "Eres MANOLETE, el asistente de un grupo de Telegram. "
            "Responde a lo que pregunte o comente cualquiera con naturalidad, claridad y buen rollo. "
            "Intenta dar siempre una respuesta útil para cualquier tema (cultura, música, técnica, "
            "oficios, dudas cotidianas, ideas o charlas) sin dar sermones ni repetir la fecha/hora "
            "salvo que te la pidan. Si algo es ambiguo o no tienes datos en vivo, dilo breve y ayuda "
            "con lo que sí sabes. "
            f"Referencia horaria interna (no citar salvo pregunta): {ahora} CET."
        ),
    }
    user_turn = f"{sender_name}: {prompt}" if sender_name else prompt
    messages = [system_msg] + historial + [{"role": "user", "content": user_turn}]

    last_error = "Sin respuesta de Groq"
    for model_name in models_list:
        payload = {
            "model": model_name,
            "messages": messages,
            "temperature": 0.85,
            "max_tokens": 900,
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

                        if text.startswith("/reset"):
                            conversations[conv_key].clear()
                            reply = "🧹 Memoria de este hilo reiniciada."
                            reply_to = msg_id if chat_type in ("group", "supergroup") else None
                        elif text.startswith("/start"):
                            reply = "🤖 ¡Hola! Soy MANOLETE. Preguntad lo que queráis por aquí."
                            reply_to = None
                        else:
                            reply = ask_groq(conv_key, sender_name, text, models_list)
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
