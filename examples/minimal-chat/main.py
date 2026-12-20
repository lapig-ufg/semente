"""minimal-chat entry point — assembles the app from the Semente framework.

Run with:  python main.py

The app registers the example channel (``POST /simple/run``,
``GET /simple/session/{user_id}``) and the example gate. ``semente.yaml`` and
the ``DomainSpec`` only enable them by name. The always-on base API lives under
``/v1`` (``/v1/health``, ``/v1/runs``, ``/v1/users/{user_id}/session_state``).
"""

from semente.build import build_app

from app.channels import SimpleChannel
from app.gates import MaxLengthGate

app = build_app(
    "semente.yaml",
    channels=[SimpleChannel()],
    gates=[MaxLengthGate(max_chars=280)],
)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=3000, reload=True)
