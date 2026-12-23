#!/usr/bin/env python3
"""Start the read-only Vibelton MCP server from any folder. See docs/mcp.md."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vibelton.mcp_server import main  # noqa: E402

main()
