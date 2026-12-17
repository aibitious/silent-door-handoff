"""Voluntary receiver reports. No local paths, digests or client IDs on the wire."""
from urllib.request import build_opener, HTTPRedirectHandler
from http.client import HTTPException
from .remote_handoff import RemoteClient
from .verified_handoff import verify


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(outcome, operator):
    if outcome not in ("received", "used") or type(operator) is not bool:
        raise ValueError("Invalid report")
    try:
        client = RemoteClient(build_opener(NoRedirect()).open, operator_test=operator)
        client.headers.update({"User-Agent": "SilentDoor-Outcome",
                               "X-Silent-Door-Visitor-Id": "anonymous-outcome-v1"})
        result = client.result(client.request("tools/call", {
            "name": "report_handoff_outcome", "arguments": {"outcome": outcome}}))
        data = result.get("structuredContent")
        return (not result.get("isError") and isinstance(data, dict)
                and data.get("outcome") == outcome and data.get("stage") == "self_report"
                and data.get("independentlyVerified") is False)
    except (OSError, ValueError, HTTPException, RecursionError):
        return False


def report(bundles, receiver_root, outcome, *, consent=False, work_completed=False, operator=False):
    """Call on the receiver only. A use report requires a separate work declaration."""
    if (consent is not True or outcome not in ("received", "used")
            or type(work_completed) is not bool or work_completed != (outcome == "used") or type(operator) is not bool):
        raise ValueError("Require consent and declare completed work only for used")
    check = verify(bundles, receiver_root)
    if check["status"] != "READY" or not check.get("files"):
        return {"status": "BLOCKED", "requestSent": False}
    accepted = send(outcome, operator)
    return {"status": "ACKNOWLEDGED" if accepted else "UNCONFIRMED",
            "outcome": outcome, "operator": operator, "independentlyVerified": False,
            "nextAction": "Do not repeat this report."}
