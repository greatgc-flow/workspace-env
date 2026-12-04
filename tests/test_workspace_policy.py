import json
from pathlib import Path


def test_workspace_template_disables_unused_inventory():
    template = Path(__file__).resolve().parents[1] / "workspace/.claude/settings.json"
    settings = json.loads(template.read_text(encoding="utf-8"))
    expected = {
        "disableClaudeAiConnectors": True,
        "enableArtifact": False,
        "skillOverrides": dict.fromkeys(
            (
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
            ),
            "off",
        ),
    }
    actual = {
        "disableClaudeAiConnectors": settings.get("disableClaudeAiConnectors"),
        "enableArtifact": settings.get("enableArtifact"),
        "skillOverrides": {
            name: settings.get("skillOverrides", {}).get(name)
            for name in expected["skillOverrides"]
        },
    }
    assert actual == expected
