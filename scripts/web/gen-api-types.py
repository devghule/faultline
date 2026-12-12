"""Writes the API's OpenAPI schema to apps/web/openapi.json (input for openapi-typescript).

    uv run python scripts/web/gen-api-types.py && pnpm --filter @faultline/web gen:api
CI regenerates both files and fails if they differ from what is committed.
"""

import json
import pathlib

from faultline_api.main import create_app

out = pathlib.Path(__file__).resolve().parents[2] / "apps" / "web" / "openapi.json"
schema = json.dumps(create_app().openapi(), indent=2, sort_keys=True)
out.write_text(schema + "\n", encoding="utf-8")
print(f"wrote {out}")
