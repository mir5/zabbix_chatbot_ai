import httpx
import time
from typing import Any, Dict, List, Optional


class ZabbixAPIError(RuntimeError):
    pass


def _to_float(x: Any) -> Optional[float]:
    try:
        return float(x)
    except Exception:
        return None


class ZabbixClient:
    """
    Zabbix JSON-RPC client for Zabbix 7.
    - Uses API token in `auth`
    - Handles error vs result
    """

    def __init__(self, url: str, token: str, timeout: float = 20.0):
        if not url:
            raise ValueError("ZABBIX_URL is empty. Put it in .env")
        if not token:
            raise ValueError("ZABBIX_TOKEN is empty. Put it in .env")

        self.url = url
        self.token = token
        self.timeout = timeout
        self._id = 1

    async def call(self, method: str, params: Dict[str, Any]) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "auth": self.token,
            "id": self._id,
        }
        self._id += 1

        async with httpx.AsyncClient(timeout=self.timeout) as c:
            r = await c.post(self.url, json=payload)
            r.raise_for_status()
            data = r.json()

        if "error" in data:
            err = data["error"]
            raise ZabbixAPIError(
                f"{method} failed [{err.get('code')}]: {err.get('message')} | {err.get('data')}"
            )

        return data.get("result")

    # ---------- Hosts ----------
    async def list_hosts(self, limit: int = 300) -> List[str]:
        res = await self.call("host.get", {
            "output": ["host", "name"],
            "sortfield": "name",
            "limit": limit
        })
        return [h.get("name") or h.get("host") for h in res]

    async def get_host(self, name: str) -> Optional[Dict[str, Any]]:
        # first: technical host
        res = await self.call("host.get", {
            "output": ["hostid", "host", "name", "status", "available"],
            "filter": {"host": [name]},
            "limit": 1
        })
        if res:
            return res[0]
        # second: visible name
        res = await self.call("host.get", {
            "output": ["hostid", "host", "name", "status", "available"],
            "filter": {"name": [name]},
            "limit": 1
        })
        return res[0] if res else None

    # ---------- Problems (Zabbix 7) ----------
    async def _problems(self, hostid: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "output": ["eventid", "name", "severity", "clock", "object", "objectid"],
            "sortfield": "eventid",      # Zabbix 7 limitation you hit
            "sortorder": "DESC",
            "limit": limit
        }
        if hostid:
            params["hostids"] = [hostid]
        return await self.call("problem.get", params) or []

    async def hosts_with_problems(self) -> str:
        problems = await self._problems(limit=50)
        if not problems:
            return "هیچ مشکلی فعال نیست ✅"

        # get triggerids from problems (object==0 => trigger)
        trigger_ids = sorted({
            str(p["objectid"]) for p in problems
            if str(p.get("object")) == "0" and p.get("objectid")
        })

        trigger_map: Dict[str, Dict[str, Any]] = {}
        if trigger_ids:
            triggers = await self.call("trigger.get", {
                "triggerids": trigger_ids,
                "output": ["triggerid", "priority"],
                "selectHosts": ["host", "name"],
                "preservekeys": True
            }) or {}
            trigger_map = triggers

        lines = []
        for p in problems:
            trig = trigger_map.get(str(p.get("objectid")), {})
            hosts = trig.get("hosts") or []
            host_name = hosts[0].get("name") if hosts else "(unknown-host)"
            lines.append(f"- {host_name} | sev={p.get('severity')} | {p.get('name')}")
        return "مشکلات فعال:\n" + "\n".join(lines)

    # ---------- Items: last values ----------
    async def _find_item(self, hostid: str, key_candidates: List[str]) -> Optional[Dict[str, Any]]:
        """
        Tries exact keys first via filter; if not found, fallback to search byAny.
        """
        # exact
        for key in key_candidates:
            items = await self.call("item.get", {
                "output": ["itemid", "name", "key_", "lastvalue", "units", "value_type"],
                "hostids": [hostid],
                "filter": {"key_": [key]},
                "limit": 1
            }) or []
            if items:
                return items[0]

        # fallback: search
        for key in key_candidates:
            items = await self.call("item.get", {
                "output": ["itemid", "name", "key_", "lastvalue", "units", "value_type"],
                "hostids": [hostid],
                "search": {"key_": key},
                "searchByAny": True,
                "limit": 1
            }) or []
            if items:
                return items[0]

        return None

    async def _net_totals_bytes(self, hostid: str) -> Dict[str, float]:
        """
        Sums lastvalue of all net.if.in[*] and net.if.out[*] items (bytes/sec usually).
        """
        def sum_items(prefix: str) -> float:
            return 0.0

        items_in = await self.call("item.get", {
            "output": ["lastvalue", "key_"],
            "hostids": [hostid],
            "search": {"key_": "net.if.in["},
            "searchByAny": True,
        }) or []

        items_out = await self.call("item.get", {
            "output": ["lastvalue", "key_"],
            "hostids": [hostid],
            "search": {"key_": "net.if.out["},
            "searchByAny": True,
        }) or []

        total_in = 0.0
        for it in items_in:
            v = _to_float(it.get("lastvalue"))
            if v is not None:
                total_in += v

        total_out = 0.0
        for it in items_out:
            v = _to_float(it.get("lastvalue"))
            if v is not None:
                total_out += v

        return {"in": total_in, "out": total_out}

    async def host_resources_summary(self, host_name: str) -> str:
        host = await self.get_host(host_name)
        if not host:
            return f"❌ سرور پیدا نشد: {host_name}"

        hostid = host["hostid"]

        # Candidates for common templates
        cpu_item = await self._find_item(hostid, [
            "system.cpu.util",
            "system.cpu.util[,system]",
            "system.cpu.util[,user]",
        ])
        ram_item = await self._find_item(hostid, [
            "vm.memory.size[pavailable]",     # percent available
            "vm.memory.size[available]",      # bytes available
        ])
        disk_item = await self._find_item(hostid, [
            "vfs.fs.size[/,pused]",           # percent used on /
            "vfs.fs.size[/,used]",            # bytes used
        ])

        net = await self._net_totals_bytes(hostid)

        # active problems for this host
        problems = await self._problems(hostid=hostid, limit=10)

        status = "enabled ✅" if host.get("status") == "0" else "disabled ⛔"
        avail_map = {"0": "unknown", "1": "available ✅", "2": "not available ❌"}
        available = avail_map.get(str(host.get("available")), str(host.get("available")))

        lines = [
            f"📌 وضعیت سرور: {host.get('name')} ({host.get('host')})",
            f"- status: {status}",
            f"- agent availability: {available}",
            "",
            "📊 منابع:",
        ]

        if cpu_item and cpu_item.get("lastvalue") is not None:
            lines.append(f"- CPU: {cpu_item['lastvalue']} %")
        else:
            lines.append("- CPU: (آیتم پیدا نشد)")

        if ram_item and ram_item.get("lastvalue") is not None:
            # اگر pavailable بود درصد است
            if str(ram_item.get("key_", "")).endswith("[pavailable]"):
                lines.append(f"- RAM available: {ram_item['lastvalue']} %")
            else:
                lines.append(f"- RAM available: {ram_item['lastvalue']} {ram_item.get('units','')}")
        else:
            lines.append("- RAM: (آیتم پیدا نشد)")

        if disk_item and disk_item.get("lastvalue") is not None:
            if "pused" in str(disk_item.get("key_", "")):
                lines.append(f"- Disk / used: {disk_item['lastvalue']} %")
            else:
                lines.append(f"- Disk / used: {disk_item['lastvalue']} {disk_item.get('units','')}")
        else:
            lines.append("- Disk: (آیتم پیدا نشد)")

        # Net totals
        # معمولاً bytes/sec هستند؛ ما به KB/s نمایش می‌دیم
        lines.append(f"- Network IN total: {net['in']/1024:.2f} KB/s")
        lines.append(f"- Network OUT total: {net['out']/1024:.2f} KB/s")

        # Problems
        lines.append("")
        if not problems:
            lines.append("✅ مشکل فعال ندارد.")
        else:
            lines.append(f"⚠️ مشکلات فعال: {len(problems)}")
            for p in problems[:5]:
                lines.append(f"- [sev={p.get('severity')}] {p.get('name')}")

        return "\n".join(lines)

    # ---------- Alarms in time range ----------
    async def alarms_in_range(self, seconds_back: int = 3600, host_name: Optional[str] = None, limit: int = 50) -> str:
        hostids = None
        if host_name:
            host = await self.get_host(host_name)
            if not host:
                return f"❌ سرور پیدا نشد: {host_name}"
            hostids = [host["hostid"]]

        time_from = int(time.time()) - int(seconds_back)

        params: Dict[str, Any] = {
            "output": ["eventid", "clock", "name", "severity", "value"],
            "sortfield": "clock",
            "sortorder": "DESC",
            "time_from": time_from,
            "value": 1,     # PROBLEM
            "limit": limit
        }
        if hostids:
            params["hostids"] = hostids

        events = await self.call("event.get", params) or []
        if not events:
            return "در این بازه زمانی آلارمی پیدا نشد ✅"

        lines = []
        for e in events:
            lines.append(f"- [sev={e.get('severity')}] {e.get('name')} (clock={e.get('clock')})")
        return "\n".join(lines)
