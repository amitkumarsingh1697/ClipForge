"""Prints the hosted API's OpenAPI description. `npm run api` in web/ makes the web app's client from it."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI  # noqa: E402

from app.hosted import add_api  # noqa: E402

app = FastAPI(title="ClipForge", version="1", separate_input_output_schemas=True)
add_api(app)
print(json.dumps(app.openapi(), indent=1, sort_keys=True))
