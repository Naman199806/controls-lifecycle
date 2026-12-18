"""Brief 266: the fault-history routes are part of the app. Their handlers existed (brief 242) but the router was never
included, so on the real stack the ticket page's "Last time" and "Close with a fix" cards got 404 Not Found."""
from api.main import create_app


def test_fault_history_routes_are_mounted():
    paths = create_app().openapi()["paths"]
    for method, path in [
        ("get", "/fault-history/last-time"),
        ("post", "/fault-history/explain"),
        ("get", "/tickets/{ticket_id}/fault-fix"),
        ("put", "/tickets/{ticket_id}/fault-fix"),
        ("post", "/tickets/{ticket_id}/fault-fix/skip"),
        ("get", "/plants/{plant_id}/fault-fix-stats"),
        ("get", "/lines/{line_id}/repeat-faults"),
    ]:
        assert method in paths.get(path, {}), f"{method.upper()} {path} is not served"
