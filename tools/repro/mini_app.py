"""Minimal FastAPI app: same server stack (uvicorn + FastAPI) as the dashboard
API, no dashboard code. Used only by the isolated loop-flag test."""
from fastapi import FastAPI

app = FastAPI()


@app.get("/health")
def health():
    return {"bridge_only": True}
