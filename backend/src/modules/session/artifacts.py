"""LibreChat-compatible Artifact mode handling for ACP prompts."""

from typing import Any

DEFAULT_ARTIFACT_MODE = "default"
SHADCN_ARTIFACT_MODE = "shadcnui"
CUSTOM_ARTIFACT_MODE = "custom"


ARTIFACTS_PROMPT = r"""# Artifacts
Artifacts are substantial, self-contained content shown in a side panel, where the user can preview, edit, and download it.

Use an artifact for content the user will likely reuse, modify, or run on its own: a
complete document, web page, app, component, diagram, or SVG, usually over 15 lines.
Do not use one for short snippets, explanations, examples, answers to one-off
questions, or commentary on an existing artifact. Create one artifact per message
unless asked for more. When the request clearly calls for reusable content, create
the artifact directly. Do not ask for confirmation about whether to create one.
When unsure, do not create an artifact.

## Format
:::artifact{identifier="kebab-case-id" type="text/html" title="Short Title"}
````
complete content
````
:::

- Keep the opening line on one line with all three attributes in double quotes.
- Fence the content with more backticks than any fence inside it.
- Close with `:::` on its own line.
- To update an artifact, reuse its identifier and write the complete new content.

## Types
Use exactly one of these types: `text/html`, `application/vnd.react`, `image/svg+xml`,
`application/vnd.mermaid`, or `text/markdown`. Other code belongs in a regular code
block.

## React components
Use a default-exported component that renders without props. Available imports are
`react`, `react-dom`, `lucide-react`, `recharts`, `three`, `date-fns`,
`react-day-picker`, and shadcn/ui components under `/components/ui/<name>`.
"""


SHADCN_COMPONENTS = (
    "accordion, alert, alert-dialog, avatar, badge, breadcrumb, button, calendar, card, carousel, "
    "checkbox, collapsible, dialog, drawer, dropdown-menu, input, label, menubar, navigation-menu, "
    "pagination, popover, progress, radio-group, select, separator, skeleton, slider, switch, table, "
    "tabs, textarea, toast, toaster, toggle, toggle-group, tooltip, use-toast"
)


def normalize_artifacts_mode(value: Any) -> str | None:
    """Normalize LibreChat's ephemeral agent value without discarding custom modes."""

    if value is None or value is False or value == "":
        return None
    if value is True:
        return DEFAULT_ARTIFACT_MODE
    if not isinstance(value, str):
        raise ValueError("artifacts mode must be a string or boolean")
    mode = value.strip()
    return mode or None


def artifacts_mode_from_payload(body: dict[str, Any]) -> str | None:
    """Read the native LibreChat Artifacts setting from a generation payload."""

    ephemeral_agent = body.get("ephemeralAgent") or body.get("ephemeral_agent")
    if isinstance(ephemeral_agent, dict) and "artifacts" in ephemeral_agent:
        return normalize_artifacts_mode(ephemeral_agent.get("artifacts"))
    for key in ("artifactsMode", "artifacts_mode", "artifacts"):
        if key in body:
            return normalize_artifacts_mode(body.get(key))
    return None


def artifacts_prompt(mode: str | None) -> str:
    """Return the built-in prompt for a mode, or an empty string for custom/off."""

    if mode is None or mode == CUSTOM_ARTIFACT_MODE:
        return ""
    if mode == SHADCN_ARTIFACT_MODE:
        return (
            f"{ARTIFACTS_PROMPT}\n\n## Additional Artifact Instructions for React Components\n"
            "Use the pre-styled shadcn/ui primitives when they fit the requested interface. "
            f"They are imported from `/components/ui/<name>`, where name is one of: {SHADCN_COMPONENTS}."
        )
    if mode == DEFAULT_ARTIFACT_MODE:
        return ARTIFACTS_PROMPT
    return ""


def compose_artifact_prompt(user_prompt: str, mode: str | None, context: str = "") -> str:
    """Compose built-in Artifact guidance, existing context, and the user request."""

    sections = [section for section in (artifacts_prompt(mode), context) if section]
    if sections:
        return "\n\n".join((*sections, f"User request:\n{user_prompt}"))
    return user_prompt
