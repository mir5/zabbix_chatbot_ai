import re
from typing import Optional


def extract_timerange_seconds(text: str) -> Optional[int]:
    t = text.strip()

    # 1 ساعت
    if re.search(r"(یک\s*ساعت|1\s*h|۱\s*ساعت|۶۰\s*دقیقه)", t):
        return 3600

    # 24 ساعت / یک روز / امروز / دیروز
    if re.search(r"(یک\s*روز|24\s*h|۲۴\s*ساعت|امروز|دیروز)", t):
        return 86400

    return None


def extract_host_name(text: str) -> Optional[str]:
    """
    استخراج نام هاست از متن.
    نکته: برای نسخه حرفه‌ای‌تر، می‌توانیم از list_hosts + fuzzy match استفاده کنیم.
    """
    # اول تلاش برای الگوهای رایج مثل SERVER-1 یا zabbix-server
    m = re.search(r"\b([A-Za-z0-9][A-Za-z0-9_.-]{2,})\b", text)
    if not m:
        return None
    cand = m.group(1).strip()

    blacklist = {
        "cpu", "ram", "disk", "network", "net", "nic",
        "status", "alarm", "alarms", "alert", "problem", "problems",
        "وضعیت", "سرور", "آلارم", "مشکل"
    }
    if cand.lower() in blacklist:
        return None
    return cand
