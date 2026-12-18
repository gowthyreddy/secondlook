"""A stdio MCP server SecondLook knows nothing about, to prove a new one needs only a policy file."""

import sys
from pathlib import Path

from fastmcp import FastMCP

FOLDER = Path(sys.argv[1])
server = FastMCP("notes")


@server.tool
def list_notes() -> list[str]:
    return sorted(p.name for p in FOLDER.iterdir())


@server.tool
def write_note(name: str, text: str) -> str:
    (FOLDER / Path(name).name).write_text(text, "utf-8")
    return "written"


if __name__ == "__main__":
    server.run(show_banner=False)
