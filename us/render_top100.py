"""Render the US listing without fetching data or writing any files.

render(payload, root=Path(...)) -> str
`root` is the US directory containing templates/index.html. It defaults to
this module's directory. Publish the returned HTML beside top100.css and
top100-ui.js. Universe validation belongs to the collecting generator.
"""
import json
from pathlib import Path


def render(payload: dict, root: Path | None = None) -> str:
    root = Path(root) if root is not None else Path(__file__).resolve().parent
    template = (root / "templates" / "index.html").read_text(encoding="utf-8")
    # JSON remains raw script text, not HTML entity encoded. Escape delimiters
    # even for application/json: HTML parsers still recognize </script> there.
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for char, escaped in (("&", "\\u0026"), ("<", "\\u003c"), (">", "\\u003e"),
                          ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        data = data.replace(char, escaped)
    return template.replace("{{TOP100_DATA}}", data)
