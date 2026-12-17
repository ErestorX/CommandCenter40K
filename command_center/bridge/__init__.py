"""The bridge: how the Servitor (WarhammerServitor's MCP server, run by Claude Code or Claude Desktop) reads
what Command Center holds and asks it to act. The contract is WarhammerServitor's
docs/command-center-bridge.md (API 1); this package is the app's side of it. No Qt here: the live windows
answer through a callable the app gives (command_center.ui.bridge_host).

    discovery.py    the per-user file saying where the bridge is: its port, token, pid, and how to start it
                    without windows
    server.py       HTTP on 127.0.0.1, bearer token, the Host / Origin guard, errors and the envelope
    provider.py     what each endpoint answers: lists, the context (live), the saved work, the meta
    headless.py     the bridge without windows (`--bridge-only`): the saved work and the meta, until idle
"""
