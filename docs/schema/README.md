# Database schema

- `schema.drawio` – editable diagram, open with [draw.io / diagrams.net](https://app.diagrams.net) (File → Open).
- `schema.png` – rendered image of the same diagram.
- `schema.svg` – vector version of the PNG.
- `build_schema.py` – generates the `.drawio` and `.svg` from the table definitions in the script. Keep it in sync with `app/models.py` when the schema changes.

Regenerate:

```bash
.venv/bin/python docs/schema/build_schema.py
```

The PNG is rendered from the SVG with any SVG-to-PNG converter (for example `rsvg-convert -z 2 schema.svg -o schema.png`).
