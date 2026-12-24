"""Report public usage signals. Does not report the caller's own files or use."""
from datetime import datetime, timezone
import json
from urllib.request import Request, urlopen
from urllib.error import URLError


def read(url):
    req = Request(url, headers={"User-Agent": "SilentDoor-Release-Metrics",
        "X-Silent-Door-Operator-Test": "true", "Cache-Control":"no-cache"})
    with urlopen(req, timeout=30) as resp:
        return json.load(resp)


def report():
    data = {"checked_utc": datetime.now(timezone.utc).isoformat(),
            "confirmed_external_installs": None, "confirmed_independent_handoffs": None,
            "note": "Asset downloads may include operators, robots, retries and mirrors. Reports are voluntary and unverified. Local activity stays private."}
    try:
        release = read("https://api.github.com/repos/aibitious/silent-door-handoff/releases/tags/v0.8.0")
        data["published_at"] = release["published_at"]
        data["asset_downloads"] = {a["name"]: a["download_count"] for a in release["assets"]}
    except (URLError, OSError, KeyError, ValueError, TypeError):
        data["asset_downloads"] = None
    try:
        obs = read("https://silent.aibitious.com/observer.json")
        stamp = datetime.fromisoformat(obs["generated_at"])
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        if not (obs["event_chain_valid"] and obs["telemetry_complete"] and 0 <= age <= 300):
            raise ValueError("Invalid or stale sample")
        stats = obs["protocol_by_experiment"]["silent-door-v0.5"]
        data["remote"] = dict(generated_at=obs["generated_at"], usage=stats["handoff_usage"],
                              completion_sources=stats.get("completion_sources"), discovery=stats.get("mcp_discovery"), plans=stats["mcp_inputs"], excluded=stats["excluded_test_events"])
    except (URLError, OSError, KeyError, ValueError, TypeError):
        data["remote"] = None
    return data


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
