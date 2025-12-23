import os
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from zabbix_client import ZabbixClient, ZabbixAPIError
from nlp_intent import IntentClassifier
from slot_extractor import extract_timerange_seconds, extract_host_name

load_dotenv()

ZABBIX_URL = os.getenv("ZABBIX_URL", "").strip()
ZABBIX_TOKEN = os.getenv("ZABBIX_TOKEN", "").strip()

app = FastAPI(title="Zabbix AI Chatbot (Zabbix 7, Offline NLP)")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # برای لوکال. اگر خواستی محدودش می‌کنیم.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

zbx = ZabbixClient(ZABBIX_URL, ZABBIX_TOKEN)
intent_clf = IntentClassifier()


class ChatIn(BaseModel):
    message: str


class ChatOut(BaseModel):
    reply: str


HELP = (
    "نمونه‌ها:\n"
    "- لیست سرورها رو بده\n"
    "- کدوم سرورها آلارم دارن؟\n"
    "- وضعیت سرور zabbix-server\n"
    "- آلارم های یک ساعت گذشته\n"
    "- آلارم های یک روز گذشته برای zabbix-server"
)


@app.post("/chat", response_model=ChatOut)
async def chat(body: ChatIn):
    text = (body.message or "").strip()
    if not text:
        return ChatOut(reply=HELP)

    try:
        intent, score = intent_clf.predict(text)

        if intent == "list_hosts":
            hosts = await zbx.list_hosts()
            return ChatOut(reply="لیست سرورها:\n" + "\n".join(f"- {h}" for h in hosts))

        if intent == "hosts_with_problems":
            return ChatOut(reply=await zbx.hosts_with_problems())

        if intent == "host_resources":
            host_name = extract_host_name(text)
            if not host_name:
                return ChatOut(reply="اسم سرور رو مشخص کن. مثال: وضعیت سرور zabbix-server")
            return ChatOut(reply=await zbx.host_resources_summary(host_name))

        if intent == "alarms_in_range":
            secs = extract_timerange_seconds(text) or 3600
            host_name = extract_host_name(text)  # optional
            return ChatOut(reply=await zbx.alarms_in_range(seconds_back=secs, host_name=host_name))

        return ChatOut(reply=f"متوجه نشدم (score={score:.2f}).\n\n{HELP}")

    except ZabbixAPIError as e:
        return ChatOut(reply=f"خطا از سمت Zabbix API: {e}")
    except Exception as e:
        return ChatOut(reply=f"خطای داخلی: {e}")
