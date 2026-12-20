"""minimal-chat entry point — assembles the app from the Semente framework.

Run with:  python main.py

The app registers the example channel (``POST /simple/run``,
``GET /simple/session/{user_id}``). ``semente.yaml`` enables ``simple`` and the
built-in ``max-length`` gate; the built-in is imported automatically because
no gate instance is passed.
"""

from semente.build import build_app

from app.channels import SimpleChannel

app = build_app("semente.yaml", channels=[SimpleChannel()])

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=3000, reload=True)
