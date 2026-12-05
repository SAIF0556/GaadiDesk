"""python -m whatsapp_sim  ->  http://localhost:8090 (set PORT to change)."""

import os

import uvicorn

from whatsapp_sim.app import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8090")), log_level="warning")
