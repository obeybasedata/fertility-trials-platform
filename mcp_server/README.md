# Fertility Trials Tracker: MCP server

Read-only access to the tracker's data for AI assistants that support the Model Context Protocol
(Claude Desktop, Claude Code and others). It reads the public JSON files of the website; no key needed.

```
pip install "mcp>=1.2" httpx
python fertility_trials_mcp.py
```

Claude Desktop: add to `claude_desktop_config.json`

```json
{"mcpServers": {"fertility-trials": {"command": "python", "args": ["C:/path/to/mcp_server/fertility_trials_mcp.py"]}}}
```

Tools: `search_trials`, `get_trial`, `get_drug`, `list_drugs`, `upcoming_readouts`, `recent_changes`.
Set `FTT_DATA_URL` to point at another copy of the data (a URL ending in `/data`, or a local folder).
