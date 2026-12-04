import json
import re
from pathlib import Path


CLAUDE_TEMPLATE = Path(__file__).resolve().parents[1] / "workspace/.claude"
SLASH_ONLY_SKILLS = {
    "keybindings-help",
    "claude-approvals",
    "schedule",
    "loop",
    "init",
    "security-review",
    "statusline-setup",
    "fewer-permission-prompts",
    "ship-local",
    "steward",
    "simplify",
    "code-review",
    "update-config",
}
REVIEWED_BUILTINS = SLASH_ONLY_SKILLS | {
    "dataviz",
    "claude-in-chrome",
    "run",
    "plugin-authoring",
    "workflow-authoring",
    "claude-api",
    "anthropic-skills:artifact-emulator",
    "anthropic-skills:built-in-browser",
    "anthropic-skills:chrome-browser",
    "anthropic-skills:computer-use",
    "anthropic-skills:deep-research",
    "anthropic-skills:docs",
    "anthropic-skills:docx",
    "anthropic-skills:google-workspace",
    "anthropic-skills:import-memory",
    "anthropic-skills:morning",
    "anthropic-skills:pdf",
    "anthropic-skills:pptx",
    "anthropic-skills:skill-creator",
    "anthropic-skills:xlsx",
}


def test_workspace_template_pins_model_visible_inventory():
    settings = json.loads((CLAUDE_TEMPLATE / "settings.json").read_text(encoding="utf-8"))
    overrides = settings["skillOverrides"]
    project_skills = set()
    author_hidden = set()
    for skill in (CLAUDE_TEMPLATE / "skills").glob("*/SKILL.md"):
        document = skill.read_text(encoding="utf-8")
        opening, _, body = document.partition("\n")
        frontmatter = body.partition("\n---\n")[0] if opening == "---" else ""
        name = re.search(r"(?m)^name:[ \t]*(.+)$", frontmatter)
        skill_name = name[1].strip().strip("'\u0022") if name else skill.parent.name
        project_skills.add(skill_name)
        if re.search(r"(?im)^disable-model-invocation:[ \t]*true[ \t]*(?:#.*)?$", frontmatter):
            author_hidden.add(skill_name)

    # An absent override defaults to model-visible, so keep the known built-ins in the inventory.
    known_skills = REVIEWED_BUILTINS | overrides.keys() | project_skills
    actual = {
        "model-visible skills": {
            name for name in known_skills - author_hidden
            if overrides.get(name) not in {"off", "user-invocable-only"}
        },
        "owner slash commands": {
            name for name in SLASH_ONLY_SKILLS if overrides.get(name) == "user-invocable-only"
        },
        "disableClaudeAiConnectors": settings.get("disableClaudeAiConnectors") is True,
        "allowedMcpServers": settings.get("allowedMcpServers"),
    }
    assert actual == {
        "model-visible skills": {"cross-check", "refresh-model-profiles", "release-peerhub", "session-close"},
        "owner slash commands": SLASH_ONLY_SKILLS,
        "disableClaudeAiConnectors": True,
        "allowedMcpServers": [],
    }
