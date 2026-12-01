"""A scripted stdio ACP agent for tests.

It stands in for what the real dsh cannot produce on demand: a hang, a fixed JSON-RPC error, a permission request that always
happens, a session that cannot be restored, an error that clears on retry.  It is a real ACP server on stdio, started through
the same runtime as any other agent.

The prompt picks the behaviour, one command per line; other text is ignored.

    chunks a|b|c           stream each piece as an agent_message_chunk, MINIMAL_ACP_DELAY seconds apart
    think text             one agent_thought_chunk
    tool id title [json]   a tool call that starts with json as rawInput and then finishes
    tool-open id title     a tool call that starts and never finishes
    usage n                a usage_update
    hang                   say "hanging" as a thought, then wait until cancelled
    stubborn               say "stuck" as a thought, then go on regardless of a cancel, so that draining it times out
    die                    write "scripted crash" to stderr and exit with code 3
    error code             fail the prompt with that JSON-RPC error code
    error-once code        the same, but only the first time on this process
    permission [id]        ask for permission for a tool call and say what was answered
    env | mcp | cwd        say the environment variable names, the MCP server names, the working directory

State is kept in the file named by MINIMAL_ACP_STATE, so a later process can restore a session.  MINIMAL_ACP_RESTORE
(resume, load or none) is what the agent advertises.
"""

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import acp
from acp.exceptions import RequestError
from acp.schema import (
    AgentMessageChunk,
    AgentThoughtChunk,
    LoadSessionResponse,
    PermissionOption,
    ResumeSessionResponse,
    SetSessionConfigOptionResponse,
    ToolCallProgress,
    ToolCallStart,
    ToolCallUpdate,
    UsageUpdate,
    UserMessageChunk,
)

RESTORE = os.environ.get("MINIMAL_ACP_RESTORE", "resume")
STATE = Path(os.environ.get("MINIMAL_ACP_STATE", "minimal_acp_state.json"))
DELAY = float(os.environ.get("MINIMAL_ACP_DELAY", "0.05"))
MODELS = [json.dumps(["platform", name], separators=(",", ":")) for name in ("model-a", "model-b")]
EFFORTS = ["", "off", "low", "high"]
CHUNKS = {
    "agent_message_chunk": AgentMessageChunk,
    "agent_thought_chunk": AgentThoughtChunk,
    "user_message_chunk": UserMessageChunk,
}
PERMISSION_OPTIONS = [
    PermissionOption.model_validate({"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"}),
    PermissionOption.model_validate({"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}),
]


def read_state() -> dict[str, Any]:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def write_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state), encoding="utf-8")


def config_options(model: str, effort: str) -> list[dict[str, Any]]:
    models = [{"value": value, "name": json.loads(value)[1]} for value in MODELS]
    efforts = [{"value": value, "name": value or "Provider default"} for value in EFFORTS]
    return [
        {
            "id": "model",
            "name": "Model",
            "category": "model",
            "type": "select",
            "currentValue": model,
            "options": [{"group": "platform", "name": "platform", "options": models}],
        },
        {
            "id": "reasoning_effort",
            "name": "Reasoning effort",
            "category": "thought_level",
            "type": "select",
            "currentValue": effort,
            "options": efforts,
        },
    ]


class MinimalAgent(acp.Agent):
    def __init__(self) -> None:
        self.conn: Any = None
        self.mcp: list[str] = []
        self.cancels: dict[str, asyncio.Event] = {}
        self.fired: set[tuple[str, str]] = set()

    def on_connect(self, conn: Any) -> None:
        self.conn = conn

    @staticmethod
    def known(session_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        state = read_state()
        if session_id not in state:
            raise RequestError.resource_not_found(session_id)
        return state, state[session_id]

    def reopen(self, session_id: str, mcp_servers: Any) -> dict[str, Any]:
        _, session = self.known(session_id)
        self.mcp = [server.name for server in mcp_servers or []]
        return session

    async def initialize(self, protocol_version, client_capabilities=None, client_info=None, **kwargs):
        session: dict[str, Any] = {"list": {}, "close": {}}
        if RESTORE == "resume":
            session["resume"] = {}
        capabilities = {
            "loadSession": RESTORE == "load",
            "promptCapabilities": {"image": False, "audio": False, "embeddedContext": False},
            "mcpCapabilities": {"http": True, "sse": False, "acp": False},
            "sessionCapabilities": session,
            "auth": {},
        }
        return acp.InitializeResponse.model_validate(
            {
                "protocolVersion": acp.PROTOCOL_VERSION,
                "agentCapabilities": capabilities,
                "authMethods": [],
                "agentInfo": {"name": "minimal-acp", "version": "0.0.1"},
            }
        )

    async def new_session(self, cwd, additional_directories=None, mcp_servers=None, **kwargs):
        session_id = uuid.uuid4().hex
        state = read_state()
        state[session_id] = {"model": MODELS[0], "effort": "", "turns": []}
        write_state(state)
        self.mcp = [server.name for server in mcp_servers or []]
        return acp.NewSessionResponse.model_validate({"sessionId": session_id, "configOptions": config_options(MODELS[0], "")})

    async def resume_session(self, session_id, cwd, additional_directories=None, mcp_servers=None, **kwargs):
        session = self.reopen(session_id, mcp_servers)
        return ResumeSessionResponse.model_validate({"configOptions": config_options(session["model"], session["effort"])})

    async def load_session(self, cwd, session_id, mcp_servers=None, additional_directories=None, **kwargs):
        session = self.reopen(session_id, mcp_servers)
        for asked, answered in session["turns"]:
            await self.send(session_id, "user_message_chunk", asked, "replay-user")
            await self.send(session_id, "agent_message_chunk", answered, "replay-agent")
        return LoadSessionResponse.model_validate({"configOptions": config_options(session["model"], session["effort"])})

    async def set_config_option(self, config_id, session_id, value, **kwargs):
        state, session = self.known(session_id)
        if config_id == "model" and value in MODELS:
            session["model"] = value
        elif config_id == "reasoning_effort" and value in EFFORTS:
            session["effort"] = value
        else:
            raise RequestError.invalid_params({"config_id": config_id, "value": value})
        write_state(state)
        return SetSessionConfigOptionResponse.model_validate(
            {"configOptions": config_options(session["model"], session["effort"])}
        )

    async def cancel(self, session_id, **kwargs):
        self.cancels.setdefault(session_id, asyncio.Event()).set()

    async def send(self, session_id: str, kind: str, text: str, message_id: str = "m1") -> None:
        content = {"type": "text", "text": text}
        update = CHUNKS[kind].model_validate({"sessionUpdate": kind, "content": content, "messageId": message_id})
        await self.conn.session_update(session_id=session_id, update=update)

    async def tool(self, session_id: str, tool_id: str, title: str, raw_input: Any, finish: bool) -> None:
        start = {"sessionUpdate": "tool_call", "toolCallId": tool_id, "title": title, "kind": "other", "status": "in_progress"}
        if raw_input is not None:
            start["rawInput"] = raw_input
        await self.conn.session_update(session_id=session_id, update=ToolCallStart.model_validate(start))
        if finish:
            output = [{"type": "content", "content": {"type": "text", "text": "done"}}]
            done = {"sessionUpdate": "tool_call_update", "toolCallId": tool_id, "status": "completed", "content": output}
            await self.conn.session_update(session_id=session_id, update=ToolCallProgress.model_validate(done))

    async def prompt(self, prompt, session_id, **kwargs):
        text = "".join(block.text for block in prompt if hasattr(block, "text"))
        cancel = self.cancels.setdefault(session_id, asyncio.Event())
        cancel.clear()
        said: list[str] = []
        for line in text.splitlines():
            if cancel.is_set():
                break
            command, _, argument = line.strip().partition(" ")
            if command == "chunks":
                for piece in argument.split("|"):
                    await self.send(session_id, "agent_message_chunk", piece)
                    said.append(piece)
                    await asyncio.sleep(DELAY)
            elif command == "think":
                await self.send(session_id, "agent_thought_chunk", argument)
            elif command in ("tool", "tool-open"):
                tool_id, title, *rest = argument.split(" ", 2)
                raw_input = json.loads(rest[0]) if rest else None
                await self.tool(session_id, tool_id, title, raw_input, command == "tool")
            elif command == "usage":
                usage = {"sessionUpdate": "usage_update", "used": int(argument), "size": 200000}
                await self.conn.session_update(session_id=session_id, update=UsageUpdate.model_validate(usage))
            elif command == "hang":
                await self.send(session_id, "agent_thought_chunk", "hanging")  # the test may cancel from here on
                await cancel.wait()
            elif command == "stubborn":
                await self.send(session_id, "agent_thought_chunk", "stuck")
                await asyncio.sleep(3600)  # a cancel sets the event above, and this ignores it
            elif command == "die":
                sys.stderr.write("scripted crash\n")
                sys.stderr.flush()
                os._exit(3)
            elif command in ("error", "error-once"):
                key = (session_id, line)
                if command == "error" or key not in self.fired:
                    self.fired.add(key)
                    raise RequestError(int(argument), "scripted error")
            elif command == "permission":
                target = ToolCallUpdate.model_validate({"toolCallId": argument or "perm-1"})
                response = await self.conn.request_permission(
                    session_id=session_id, tool_call=target, options=PERMISSION_OPTIONS
                )
                outcome = response.outcome
                answer = f"selected:{outcome.option_id}" if outcome.outcome == "selected" else "cancelled"
                await self.send(session_id, "agent_message_chunk", answer)
                said.append(answer)
            elif command in ("env", "mcp", "cwd"):
                info = {"env": sorted(os.environ), "mcp": self.mcp, "cwd": os.getcwd()}[command]
                payload = json.dumps(info)
                await self.send(session_id, "agent_message_chunk", payload)
                said.append(payload)
        state, session = self.known(session_id)
        session["turns"].append([text, "".join(said)])
        write_state(state)
        return acp.PromptResponse.model_validate({"stopReason": "cancelled" if cancel.is_set() else "end_turn"})


if __name__ == "__main__":
    asyncio.run(acp.run_agent(MinimalAgent()))
