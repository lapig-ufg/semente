"""feature-crud entry point. Run the no-LLM walkthrough with:  python demo.py [--online]"""

from semente.build import build_app

app = build_app("semente.yaml")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=3000, reload=True)
