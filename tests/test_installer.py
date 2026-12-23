"""Behavior tests for ``sync_ai_rules.py`` explicit-ownership distribution.

The tests run the real installer against an isolated temporary ``HOME`` and a
temporary fixture source tree, so they never touch the operator's configuration.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import override

from tests import harness
from tests.harness import InstallerFixture

SKILL_PRIMARY = harness.SKILL_DIRS[0]
BLOCK_BEGIN = "<!-- BEGIN personal-agent-config (managed) -->"
BLOCK_END = "<!-- END personal-agent-config -->"
PREVIOUS_BLOCK_BEGIN = "<!-- BEGIN awesome-ai-prompts (managed) -->"
PREVIOUS_BLOCK_END = "<!-- END awesome-ai-prompts -->"


class InstallerTestCase(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.fx = InstallerFixture(Path(self._tmp.name))
        self.fx.set_doc("rules.md", "# Rules\n\nBody.\n")
        self.fx.set_skill(
            "alpha",
            {"SKILL.md": "---\nname: alpha\ndescription: A.\n---\nbody\n"},
        )
        self.fx.set_command("cmd.md", "---\ndescription: C.\nagent: plan\n---\nbody\n")


class EmptyInstallationTests(InstallerTestCase):
    def test_complete_general_guidelines_once_per_managed_block(self) -> None:
        source = (harness.REPO_ROOT / "docs/general-guidelines.md").read_text(encoding="utf-8")
        self.fx.set_doc("general-guidelines.md", source)
        for agent in harness.RULE_PATHS:
            path = self.fx.rules(agent)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Personal preface\n", encoding="utf-8")
        for install in ("first", "repeat"):
            result = self.fx.run()
            self.assertEqual(0, result.returncode, result.stderr)
            for agent in harness.RULE_PATHS:
                with self.subTest(agent=agent, install=install):
                    path = self.fx.rules(agent)
                    text = path.read_text(encoding="utf-8")
                    self.assertEqual(1, text.count(BLOCK_BEGIN))
                    self.assertEqual(1, text.count(BLOCK_END))
                    prefix, _, rest = text.partition(BLOCK_BEGIN)
                    block, _, suffix = rest.partition(BLOCK_END)
                    self.assertEqual(1, block.count(source))
                    self.assertIn("# Rules", block)
                    self.assertEqual("Personal preface", prefix.strip())
                    if install == "first":
                        path.write_text(text + "Personal footer\n", encoding="utf-8")
                    else:
                        self.assertEqual("Personal footer", suffix.strip())

    def test_empty_installation_populates_every_target(self) -> None:
        result = self.fx.run()
        self.assertEqual(0, result.returncode, result.stderr)

        for agent in harness.RULE_PATHS:
            text = self.fx.rules(agent).read_text(encoding="utf-8")
            self.assertIn(BLOCK_BEGIN, text)
            self.assertIn(BLOCK_END, text)
            self.assertIn("# Rules", text)

        for agent in harness.COMMAND_DIRS:
            self.assertTrue((self.fx.commands_dir(agent) / "cmd.md").is_file())

        for directory in harness.SKILL_DIRS:
            self.assertTrue((self.fx.skill(directory, "alpha") / "SKILL.md").is_file())

        self.assertTrue(self.fx.manifest_file().is_file())

    def test_skill_sidecars_excluded_only_at_skill_root(self) -> None:
        self.fx.set_skill(
            "alpha",
            {
                "SKILL.md": "---\nname: alpha\ndescription: A.\n---\nbody\n",
                "agents/helper.md": "sidecar\n",
                "nested/agents/keep.md": "nested\n",
                ".DS_Store": "junk\n",
            },
        )
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.skill(SKILL_PRIMARY, "alpha")
        self.assertTrue((target / "SKILL.md").is_file())
        self.assertFalse((target / "agents").exists())
        self.assertTrue((target / "nested" / "agents" / "keep.md").is_file())
        self.assertFalse((target / ".DS_Store").exists())

    def test_codex_manual_policy_is_generated_only_for_user_invoked_skills(self) -> None:
        self.fx.set_skill(
            "alpha",
            {
                "SKILL.md": "---\nname: alpha\ndescription: A.\ndisable-model-invocation: true\n---\nbody\n",
                "agents/openai.yaml": "policy:\n  allow_implicit_invocation: true\n",
            },
        )
        self.fx.set_skill("beta", {"SKILL.md": "---\nname: beta\ndescription: B.\n---\nbody\n"})
        result = self.fx.run()
        self.assertEqual(0, result.returncode, result.stderr)

        shared = self.fx.skill(SKILL_PRIMARY, "alpha")
        generated = (shared / "agents/openai.yaml").read_text(encoding="utf-8")
        self.assertEqual("policy:\n  allow_implicit_invocation: false\n", generated)
        self.assertFalse((self.fx.skill(SKILL_PRIMARY, "beta") / "agents").exists())
        self.assertFalse((self.fx.skill(harness.SKILL_DIRS[1], "alpha") / "agents").exists())
        manifest_key = (shared / "agents/openai.yaml").relative_to(self.fx.home).as_posix()
        self.assertEqual("skill", self.fx.manifest()["files"][manifest_key]["kind"])

    def test_user_owned_codex_policy_blocks_generation(self) -> None:
        self.fx.set_skill(
            "alpha",
            {"SKILL.md": "---\nname: alpha\ndescription: A.\ndisable-model-invocation: true\n---\nbody\n"},
        )
        sidecar = self.fx.skill(SKILL_PRIMARY, "alpha") / "agents/openai.yaml"
        sidecar.parent.mkdir(parents=True)
        sidecar.write_text("USER OWNED\n", encoding="utf-8")

        result = self.fx.run()
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("USER OWNED\n", sidecar.read_text(encoding="utf-8"))
        self.assertFalse(self.fx.manifest_file().exists())

    def test_repeated_runs_are_idempotent(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        first = {agent: self.fx.rules(agent).read_bytes() for agent in harness.RULE_PATHS}
        self.assertEqual(0, self.fx.run().returncode)
        second = {agent: self.fx.rules(agent).read_bytes() for agent in harness.RULE_PATHS}
        self.assertEqual(first, second)


class ExampleInstallationTests(InstallerTestCase):
    def test_installed_rule_links_resolve_for_each_agent(self) -> None:
        shutil.copytree(harness.REPO_ROOT / "docs", self.fx.src / "docs", dirs_exist_ok=True)
        sources = {f.name: f.read_bytes() for f in (self.fx.src / "docs/rule-examples").glob("*.md")}
        self.assertEqual({"typescript.md", "sql-plsql.md"}, sources.keys())
        for install in ("first", "repeat"):
            result = self.fx.run()
            self.assertEqual(0, result.returncode, result.stderr)
            for agent in harness.RULE_PATHS:
                with self.subTest(agent=agent, install=install):
                    rules = self.fx.rules(agent)
                    block = rules.read_text(encoding="utf-8")
                    links = set(re.findall(r"\]\(rule-examples/([a-z-]+\.md)\)", block))
                    self.assertEqual(sources.keys(), links)
                    for link in links:
                        example = rules.parent / "rule-examples" / link
                        self.assertEqual(sources[link], example.read_bytes())
                        self.assertNotIn(sources[link].decode().splitlines()[0] + "\n", block)
                        key = example.relative_to(self.fx.home).as_posix()
                        self.assertEqual("example", self.fx.manifest()["files"][key]["kind"])
        self.assertEqual(0, self.fx.run("--check").returncode)
        self.assertEqual(0, self.fx.run("--uninstall", "--agent", "pi").returncode)
        self.assertFalse((self.fx.rules("pi").parent / "rule-examples").exists())
        self.assertTrue((self.fx.rules("opencode").parent / "rule-examples/typescript.md").is_file())
        self.assertEqual(0, self.fx.run("--check").returncode)
        self.assertEqual(0, self.fx.run("--restore", "latest").returncode)
        self.assertEqual(0, self.fx.run("--check").returncode)
        self.assertTrue((self.fx.rules("pi").parent / "rule-examples/typescript.md").is_file())

    def test_example_ownership_and_scoped_updates(self) -> None:
        source = self.fx.src / "docs/rule-examples/guide.md"
        source.parent.mkdir()
        source.write_text("first\n", encoding="utf-8")
        installed = self.fx.rules("opencode").parent / "rule-examples/guide.md"
        selected = ("--agent", "opencode")
        self.assertEqual(0, self.fx.run(*selected, "--dry-run").returncode)
        self.assertFalse(installed.exists())
        self.assertEqual(0, self.fx.run(*selected).returncode)
        self.assertEqual("first\n", installed.read_text(encoding="utf-8"))
        self.assertFalse((self.fx.rules("codex").parent / "rule-examples").exists())
        installed.unlink()
        missing = self.fx.run("--check")
        self.assertNotEqual(0, missing.returncode)
        self.assertIn("missing", missing.stdout)
        self.assertEqual(0, self.fx.run(*selected).returncode)
        source.write_text("second\n", encoding="utf-8")
        self.assertNotEqual(0, self.fx.run("--check").returncode)
        self.assertEqual(0, self.fx.run(*selected).returncode)
        self.assertEqual("second\n", installed.read_text(encoding="utf-8"))
        installed.write_text("personal\n", encoding="utf-8")
        self.assertNotEqual(0, self.fx.run("--check").returncode)
        self.assertNotEqual(0, self.fx.run(*selected).returncode)
        self.assertEqual(0, self.fx.run(*selected, "--uninstall").returncode)
        self.assertEqual("personal\n", installed.read_text(encoding="utf-8"))

    def test_retained_rules_keep_their_references(self) -> None:
        source = self.fx.src / "docs/rule-examples/guide.md"
        source.parent.mkdir()
        source.write_text("first\n", encoding="utf-8")
        self.fx.set_doc("rules.md", "See [guide](rule-examples/guide.md).\n")
        self.assertEqual(0, self.fx.run().returncode)
        rules = self.fx.rules("opencode")
        rules.write_text(rules.read_text(encoding="utf-8").replace("See", "Read"), encoding="utf-8")
        self.assertEqual(0, self.fx.run("--uninstall").returncode)
        self.assertEqual(source.read_bytes(), (rules.parent / "rule-examples/guide.md").read_bytes())
        self.assertFalse((self.fx.rules("codex").parent / "rule-examples").exists())
        self.assertEqual(0, self.fx.run("--uninstall", "--force").returncode)
        self.assertFalse((rules.parent / "rule-examples").exists())

    def test_unmanaged_examples_survive_force_and_obsolete_cleanup(self) -> None:
        source = self.fx.src / "docs/rule-examples/guide.md"
        source.parent.mkdir()
        source.write_text("example\n", encoding="utf-8")
        installed = self.fx.rules("opencode").parent / "rule-examples/guide.md"
        installed.parent.mkdir(parents=True)
        installed.write_text("personal\n", encoding="utf-8")
        self.assertNotEqual(0, self.fx.run("--force").returncode)
        self.assertFalse(self.fx.rules("opencode").exists())
        personal = installed.rename(installed.with_name("personal.md"))
        self.assertEqual(0, self.fx.run().returncode)
        source.unlink()
        self.assertEqual(0, self.fx.run().returncode)
        self.assertFalse(installed.exists())
        self.assertEqual("personal\n", personal.read_text(encoding="utf-8"))

    def test_redirected_example_directory_never_confers_ownership(self) -> None:
        source = self.fx.src / "docs/rule-examples/guide.md"
        source.parent.mkdir()
        source.write_text("first\n", encoding="utf-8")
        self.assertEqual(0, self.fx.run("--agent", "opencode").returncode)
        directory = self.fx.rules("opencode").parent / "rule-examples"
        moved = directory.rename(self.fx.home / "personal")
        directory.symlink_to(moved, target_is_directory=True)
        self.assertNotEqual(0, self.fx.run("--check").returncode)
        self.assertNotEqual(0, self.fx.run("--restore", "latest").returncode)
        self.assertTrue(self.fx.rules("opencode").is_file())
        source.write_text("second\n", encoding="utf-8")
        self.assertNotEqual(0, self.fx.run("--force").returncode)
        self.assertEqual(0, self.fx.run("--uninstall", "--force").returncode)
        self.assertEqual("first\n", (moved / "guide.md").read_text(encoding="utf-8"))


class ManagedSkillTests(InstallerTestCase):
    def test_managed_skill_is_updated_in_place(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.skill(SKILL_PRIMARY, "alpha") / "SKILL.md"
        self.fx.set_skill(
            "alpha",
            {"SKILL.md": "---\nname: alpha\ndescription: A.\n---\nversion two\n"},
        )
        self.assertEqual(0, self.fx.run().returncode)
        self.assertIn("version two", target.read_text(encoding="utf-8"))

    def test_local_drift_of_managed_skill_is_refused_then_forced(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.skill(SKILL_PRIMARY, "alpha") / "SKILL.md"
        target.write_text("LOCAL DRIFT\n", encoding="utf-8")

        refused = self.fx.run()
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("locally modified skill", refused.stderr)
        self.assertEqual("LOCAL DRIFT\n", target.read_text(encoding="utf-8"))

        forced = self.fx.run("--force")
        self.assertEqual(0, forced.returncode, forced.stderr)
        self.assertNotIn("LOCAL DRIFT", target.read_text(encoding="utf-8"))

    def test_removed_managed_skill_is_pruned_and_unmanaged_survives(self) -> None:
        self.fx.set_skill(
            "beta",
            {"SKILL.md": "---\nname: beta\ndescription: B.\n---\nbody\n"},
        )
        self.assertEqual(0, self.fx.run().returncode)

        unmanaged = self.fx.skill(SKILL_PRIMARY, "gamma")
        unmanaged.mkdir(parents=True)
        (unmanaged / "SKILL.md").write_text("GAMMA\n", encoding="utf-8")

        self.fx.remove_skill("beta")
        self.assertEqual(0, self.fx.run().returncode)

        for directory in harness.SKILL_DIRS:
            self.assertFalse(self.fx.skill(directory, "beta").exists())
        self.assertTrue((unmanaged / "SKILL.md").is_file())
        managed = self.fx.manifest()["files"]
        self.assertNotIn(".agents/skills/gamma/SKILL.md", managed)

    def test_unmanaged_skill_collision_is_refused(self) -> None:
        clash = self.fx.home / Path(".agents/skills") / "alpha"
        clash.mkdir(parents=True)
        (clash / "SKILL.md").write_text("LOCAL\n", encoding="utf-8")

        result = self.fx.run()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("refusing to replace unmanaged skill", result.stderr)
        self.assertEqual("LOCAL\n", (clash / "SKILL.md").read_text(encoding="utf-8"))


class RulesTests(InstallerTestCase):
    def test_unmanaged_rules_file_is_preserved_with_managed_block(self) -> None:
        for agent in harness.RULE_PATHS:
            path = self.fx.rules(agent)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# LOCAL RULES\n", encoding="utf-8")

        result = self.fx.run()
        self.assertEqual(0, result.returncode, result.stderr)

        for agent in harness.RULE_PATHS:
            text = self.fx.rules(agent).read_text(encoding="utf-8")
            self.assertIn("# LOCAL RULES", text)
            self.assertIn(BLOCK_BEGIN, text)
            self.assertIn("# Rules", text)

    def test_managed_rules_block_is_refreshed_preserving_surrounding_content(
        self,
    ) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        path = self.fx.rules("opencode")
        text = path.read_text(encoding="utf-8")
        path.write_text("# Personal\n\n" + text + "\n# Trailing\n", encoding="utf-8")
        self.fx.set_doc("rules.md", "# Rules\n\nUpdated body.\n")

        self.assertEqual(0, self.fx.run().returncode)

        updated = path.read_text(encoding="utf-8")
        self.assertIn("# Personal", updated)
        self.assertIn("# Trailing", updated)
        self.assertIn("Updated body.", updated)
        self.assertEqual(1, updated.count(BLOCK_BEGIN))
        self.assertEqual(1, updated.count(BLOCK_END))

    def test_global_rules_are_not_limited_by_the_codex_project_budget(self) -> None:
        self.fx.set_doc("rules.md", "x" * 40000 + "\n")
        config = self.fx.home / ".codex" / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text("project_doc_max_bytes = 1\n", encoding="utf-8")

        result = self.fx.run("--agent", "codex")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn("project_doc_max_bytes", result.stdout)
        self.assertNotIn("truncate", result.stdout)
        self.assertEqual("project_doc_max_bytes = 1\n", config.read_text(encoding="utf-8"))

    def test_global_override_files_warn_and_remain_unchanged(self) -> None:
        overrides = {
            self.fx.home / ".codex/AGENTS.override.md": "CODEX OVERRIDE\n",
            self.fx.home / ".pi/agent/AGENTS.override.md": "PI OVERRIDE\n",
        }
        for path, content in overrides.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        dry_run = self.fx.run("--dry-run")
        self.assertEqual(0, dry_run.returncode, dry_run.stderr)
        result = self.fx.run()
        self.assertEqual(0, result.returncode, result.stderr)
        check = self.fx.run("--check")
        self.assertEqual(0, check.returncode, check.stderr)

        for path, content in overrides.items():
            with self.subTest(path=path):
                self.assertIn(f"{path} shadows the installed global rules", dry_run.stdout)
                self.assertIn(f"{path} shadows the installed global rules", result.stdout)
                self.assertIn(f"{path} shadows the installed global rules", check.stdout)
                self.assertEqual(content, path.read_text(encoding="utf-8"))
                self.assertNotIn(str(path.relative_to(self.fx.home)), self.fx.manifest()["files"])

    def test_empty_codex_override_does_not_warn(self) -> None:
        override = self.fx.home / ".codex/AGENTS.override.md"
        override.parent.mkdir(parents=True)
        override.write_text(" \n\t\n", encoding="utf-8")

        result = self.fx.run("--agent", "codex")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn("shadows", result.stdout)
        self.assertEqual(" \n\t\n", override.read_text(encoding="utf-8"))

    def test_locally_modified_rules_block_is_refused_then_forced(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        path = self.fx.rules("opencode")
        path.write_text(
            path.read_text(encoding="utf-8").replace("Body.", "LOCAL EDIT"),
            encoding="utf-8",
        )

        refused = self.fx.run()
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("locally modified rules block", refused.stderr)
        self.assertIn("LOCAL EDIT", path.read_text(encoding="utf-8"))

        forced = self.fx.run("--force")
        self.assertEqual(0, forced.returncode, forced.stderr)
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("LOCAL EDIT", text)
        self.assertIn("Body.", text)


class MarkerMigrationTests(InstallerTestCase):
    def test_previous_markers_are_rewritten_in_place(self) -> None:
        for agent in harness.RULE_PATHS:
            path = self.fx.rules(agent)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                f"# Personal\n\n{PREVIOUS_BLOCK_BEGIN}\nOLD BODY\n{PREVIOUS_BLOCK_END}\n\n# Trailing\n",
                encoding="utf-8",
            )

        result = self.fx.run()
        self.assertEqual(0, result.returncode, result.stderr)

        for agent in harness.RULE_PATHS:
            text = self.fx.rules(agent).read_text(encoding="utf-8")
            self.assertEqual(1, text.count(BLOCK_BEGIN))
            self.assertEqual(1, text.count(BLOCK_END))
            self.assertNotIn(PREVIOUS_BLOCK_BEGIN, text)
            self.assertNotIn(PREVIOUS_BLOCK_END, text)
            self.assertIn("# Personal", text)
            self.assertIn("# Trailing", text)
            self.assertIn("# Rules", text)
            self.assertNotIn("OLD BODY", text)

    def test_mixed_generation_markers_are_refused(self) -> None:
        path = self.fx.rules("opencode")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{BLOCK_BEGIN}\nBODY\n{PREVIOUS_BLOCK_END}\n", encoding="utf-8")

        result = self.fx.run()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("malformed block", result.stderr)
        self.assertIn("BODY", path.read_text(encoding="utf-8"))


class CommandTests(InstallerTestCase):
    def test_unmanaged_command_is_refused(self) -> None:
        for agent in harness.COMMAND_DIRS:
            directory = self.fx.commands_dir(agent)
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "cmd.md").write_text("LOCAL COMMAND\n", encoding="utf-8")

        result = self.fx.run()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("refusing to replace unmanaged command", result.stderr)
        for agent in harness.COMMAND_DIRS:
            self.assertEqual(
                "LOCAL COMMAND\n",
                (self.fx.commands_dir(agent) / "cmd.md").read_text(encoding="utf-8"),
            )

    def test_managed_command_is_updated_and_obsolete_is_removed(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        unmanaged = self.fx.commands_dir("opencode") / "user.md"
        unmanaged.write_text("USER\n", encoding="utf-8")

        self.fx.set_command("cmd.md", "---\ndescription: C2.\nagent: plan\n---\nversion two\n")
        self.assertEqual(0, self.fx.run().returncode)
        for agent in harness.COMMAND_DIRS:
            self.assertIn(
                "version two",
                (self.fx.commands_dir(agent) / "cmd.md").read_text(encoding="utf-8"),
            )

        self.fx.remove_command("cmd.md")
        self.assertEqual(0, self.fx.run().returncode)
        for agent in harness.COMMAND_DIRS:
            self.assertFalse((self.fx.commands_dir(agent) / "cmd.md").exists())
        self.assertEqual("USER\n", unmanaged.read_text(encoding="utf-8"))

    def test_locally_modified_managed_command_is_refused_then_forced(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.commands_dir("opencode") / "cmd.md"
        target.write_text("LOCAL COMMAND\n", encoding="utf-8")

        refused = self.fx.run()
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("locally modified command", refused.stderr)
        self.assertEqual("LOCAL COMMAND\n", target.read_text(encoding="utf-8"))

        forced = self.fx.run("--force")
        self.assertEqual(0, forced.returncode, forced.stderr)
        self.assertIn("description: C.", target.read_text(encoding="utf-8"))

    def test_missing_managed_command_is_recreated(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.commands_dir("opencode") / "cmd.md"
        target.unlink()

        self.assertEqual(0, self.fx.run().returncode)
        self.assertTrue(target.is_file())


class ManifestTests(InstallerTestCase):
    def test_manifest_records_repo_and_content_hashes(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        manifest = self.fx.manifest()

        self.assertEqual(1, manifest["version"])
        self.assertEqual("unknown", manifest["repo"])

        files = manifest["files"]
        self.assertIn(".config/opencode/commands/cmd.md", files)
        self.assertIn(".agents/skills/alpha/SKILL.md", files)
        self.assertEqual(64, len(files[".agents/skills/alpha/SKILL.md"]["sha256"]))

        blocks = manifest["blocks"]
        for agent in harness.RULE_PATHS:
            self.assertIn(str(harness.RULE_PATHS[agent]), blocks)
            self.assertEqual(64, len(blocks[str(harness.RULE_PATHS[agent])]["sha256"]))


class LegacyMigrationTests(InstallerTestCase):
    def _seed_legacy_install(self) -> None:
        ai_rules = self.fx.home / ".ai-rules"
        ai_rules.mkdir(parents=True, exist_ok=True)
        (ai_rules / "installed").write_text("deadbeef\n", encoding="utf-8")
        (ai_rules / "managed-skills").write_text("alpha\n", encoding="utf-8")

        for agent in harness.RULE_PATHS:
            path = self.fx.rules(agent)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "<!-- awesome-ai-prompts deadbeef -->\n\n# Rules\n\nOLD\n",
                encoding="utf-8",
            )
        for agent in harness.COMMAND_DIRS:
            directory = self.fx.commands_dir(agent)
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "cmd.md").write_text("OLD COMMAND\n", encoding="utf-8")
            (directory / "personal.md").write_text("MINE\n", encoding="utf-8")
        for directory in harness.SKILL_DIRS:
            skill = self.fx.skill(directory, "alpha")
            skill.mkdir(parents=True, exist_ok=True)
            (skill / "SKILL.md").write_text("OLD SKILL\n", encoding="utf-8")

    def test_migration_does_not_adopt_personal_skill_files(self) -> None:
        self._seed_legacy_install()
        notes = self.fx.skill(SKILL_PRIMARY, "alpha") / "personal.md"
        notes.write_text("MINE\n", encoding="utf-8")
        self.assertEqual(0, self.fx.run().returncode)
        self.assertNotIn(".agents/skills/alpha/personal.md", self.fx.manifest()["files"])
        self.assertEqual(0, self.fx.run("--uninstall", "--force").returncode)
        self.assertEqual("MINE\n", notes.read_text(encoding="utf-8"))

    def test_migration_does_not_adopt_generated_codex_policy(self) -> None:
        self._seed_legacy_install()
        self.fx.set_skill(
            "alpha",
            {"SKILL.md": "---\nname: alpha\ndescription: A.\ndisable-model-invocation: true\n---\nbody\n"},
        )
        sidecar = self.fx.skill(SKILL_PRIMARY, "alpha") / "agents/openai.yaml"
        sidecar.parent.mkdir(parents=True)
        sidecar.write_text("USER OWNED\n", encoding="utf-8")

        result = self.fx.run()
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("USER OWNED\n", sidecar.read_text(encoding="utf-8"))

    def test_legacy_uninstall_requires_verified_ownership(self) -> None:
        self._seed_legacy_install()
        before = harness.snapshot(self.fx.home, harness.INSTALL_TARGETS)
        result = self.fx.run("--uninstall", "--force")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("legacy", result.stderr)
        self.assertEqual(before, harness.snapshot(self.fx.home, harness.INSTALL_TARGETS))

    def test_legacy_install_migrates_without_refusing(self) -> None:
        self._seed_legacy_install()

        result = self.fx.run()

        self.assertEqual(0, result.returncode, result.stderr)
        for agent in harness.RULE_PATHS:
            text = self.fx.rules(agent).read_text(encoding="utf-8")
            self.assertIn(BLOCK_BEGIN, text)
            self.assertNotIn("OLD", text)
        for agent in harness.COMMAND_DIRS:
            self.assertIn(
                "description: C.",
                (self.fx.commands_dir(agent) / "cmd.md").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "MINE\n",
                (self.fx.commands_dir(agent) / "personal.md").read_text(encoding="utf-8"),
            )
        for directory in harness.SKILL_DIRS:
            self.assertIn(
                "body",
                (self.fx.skill(directory, "alpha") / "SKILL.md").read_text(encoding="utf-8"),
            )
        self.assertTrue(self.fx.manifest_file().is_file())
        self.assertFalse((self.fx.home / ".ai-rules" / "installed").exists())
        self.assertFalse((self.fx.home / ".ai-rules" / "managed-skills").exists())


class HomeIsolationTests(InstallerTestCase):
    def test_isolated_home_never_mutates_real_home(self) -> None:
        real_home = Path.home()
        before = harness.snapshot(real_home, harness.REAL_HOME_TARGETS)

        result = self.fx.run()

        after = harness.snapshot(real_home, harness.REAL_HOME_TARGETS)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(before, after)
        self.assertIn(str(self.fx.home), result.stdout)
        self.assertFalse((self.fx.home / ".ai-rules" / "src").exists())


class DryRunTests(InstallerTestCase):
    def test_dry_run_reports_plan_and_changes_nothing(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        before = harness.snapshot(self.fx.home, harness.INSTALL_TARGETS)

        self.fx.set_doc("rules.md", "# Rules\n\nChanged body.\n")
        self.fx.set_command("new.md", "---\ndescription: N.\nagent: plan\n---\nnew\n")
        self.fx.remove_command("cmd.md")

        result = self.fx.run("--dry-run")
        self.assertEqual(0, result.returncode, result.stderr)
        output = result.stdout
        self.assertIn("dry run:", output)
        self.assertIn("create", output)
        self.assertIn("update", output)
        self.assertIn("remove", output)
        self.assertIn("unchanged", output)
        self.assertIn("new.md", output)
        self.assertIn("cmd.md", output)

        after = harness.snapshot(self.fx.home, harness.INSTALL_TARGETS)
        self.assertEqual(before, after)

        self.assertEqual(0, self.fx.run().returncode)
        self.assertIn("Changed body.", self.fx.rules("opencode").read_text())
        for agent in harness.COMMAND_DIRS:
            self.assertTrue((self.fx.commands_dir(agent) / "new.md").is_file())
            self.assertFalse((self.fx.commands_dir(agent) / "cmd.md").exists())

    def test_dry_run_reports_conflicts_without_failing(self) -> None:
        path = self.fx.commands_dir("opencode") / "cmd.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("LOCAL\n", encoding="utf-8")

        result = self.fx.run("--dry-run")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("conflict", result.stdout)
        self.assertEqual("LOCAL\n", path.read_text(encoding="utf-8"))


class AgentSelectionTests(InstallerTestCase):
    def test_single_agent_limits_targets(self) -> None:
        result = self.fx.run("--agent", "claude")
        self.assertEqual(0, result.returncode, result.stderr)

        self.assertTrue(self.fx.rules("claude").is_file())
        for other in ("opencode", "codex", "pi"):
            self.assertFalse(self.fx.rules(other).exists())
        self.assertTrue((self.fx.commands_dir("claude") / "cmd.md").is_file())
        for other in ("opencode", "codex", "pi"):
            self.assertFalse(self.fx.commands_dir(other).exists())
        self.assertTrue((self.fx.skill(Path(".claude/skills"), "alpha") / "SKILL.md").is_file())
        self.assertFalse((self.fx.home / Path(".agents/skills")).exists())

    def test_multiple_agents_share_skills_directory(self) -> None:
        result = self.fx.run("--agent", "opencode", "--agent", "pi")
        self.assertEqual(0, result.returncode, result.stderr)

        self.assertTrue(self.fx.rules("opencode").is_file())
        self.assertTrue(self.fx.rules("pi").is_file())
        self.assertFalse(self.fx.rules("claude").exists())
        self.assertFalse(self.fx.rules("codex").exists())
        self.assertTrue((self.fx.skill(harness.SKILL_DIRS[0], "alpha") / "SKILL.md").is_file())
        self.assertFalse((self.fx.home / Path(".claude/skills")).exists())

    def test_unknown_agent_is_rejected(self) -> None:
        result = self.fx.run("--agent", "bogus")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("unknown agent", result.stderr)

    def test_selected_run_leaves_other_agents_untouched(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        claude_rules = self.fx.rules("claude").read_bytes()
        claude_command = (self.fx.commands_dir("claude") / "cmd.md").read_bytes()

        self.assertEqual(0, self.fx.run("--agent", "opencode").returncode)

        self.assertEqual(claude_rules, self.fx.rules("claude").read_bytes())
        self.assertEqual(
            claude_command,
            (self.fx.commands_dir("claude") / "cmd.md").read_bytes(),
        )
        self.assertIn(".claude/CLAUDE.md", self.fx.manifest()["blocks"])


class RollbackTests(InstallerTestCase):
    def test_failed_mutation_rolls_back_every_change(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        self.fx.set_doc("rules.md", "# Rules\n\nChanged body.\n")

        # Occupy a command file path's parent with a regular file so the write
        # fails partway through the run, after the rules files are updated.
        commands = self.fx.commands_dir("opencode")
        shutil.rmtree(commands)
        commands.write_text("not a directory\n", encoding="utf-8")

        before = harness.snapshot(self.fx.home, harness.INSTALL_TARGETS)
        result = self.fx.run()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("rolled back", result.stderr)
        self.assertNotIn("Changed body.", self.fx.rules("opencode").read_text())
        after = harness.snapshot(self.fx.home, harness.INSTALL_TARGETS)
        self.assertEqual(before, after)


class UninstallTests(InstallerTestCase):
    def test_partial_uninstall_keeps_skills_for_remaining_consumers(self) -> None:
        self.assertEqual(0, self.fx.run("--agent", "pi", "--agent", "codex").returncode)
        self.assertEqual(0, self.fx.run("--uninstall", "--agent", "pi").returncode)
        self.assertTrue((self.fx.skill(SKILL_PRIMARY, "alpha") / "SKILL.md").is_file())
        self.assertEqual(0, self.fx.run("--check").returncode)
        self.assertEqual(0, self.fx.run("--uninstall", "--agent", "codex").returncode)
        self.assertFalse(self.fx.skill(SKILL_PRIMARY, "alpha").exists())

    def test_uninstall_removes_only_managed_content(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        user_command = self.fx.commands_dir("opencode") / "user.md"
        user_command.write_text("USER\n", encoding="utf-8")
        rules = self.fx.rules("opencode")
        rules.write_text("# PERSONAL\n\n" + rules.read_text(encoding="utf-8"), encoding="utf-8")

        result = self.fx.run("--uninstall")
        self.assertEqual(0, result.returncode, result.stderr)

        self.assertTrue(user_command.is_file())
        text = rules.read_text(encoding="utf-8")
        self.assertIn("# PERSONAL", text)
        self.assertNotIn(BLOCK_BEGIN, text)
        self.assertFalse(self.fx.manifest_file().exists())
        for agent in harness.COMMAND_DIRS:
            self.assertFalse((self.fx.commands_dir(agent) / "cmd.md").exists())
        for directory in harness.SKILL_DIRS:
            self.assertFalse(self.fx.skill(directory, "alpha").exists())

    def test_uninstall_keeps_locally_modified_file(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.commands_dir("opencode") / "cmd.md"
        target.write_text("LOCAL\n", encoding="utf-8")

        result = self.fx.run("--uninstall")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("LOCAL\n", target.read_text(encoding="utf-8"))
        self.assertTrue(self.fx.manifest_file().is_file())
        self.assertFalse((self.fx.commands_dir("claude") / "cmd.md").exists())

    def test_uninstall_force_removes_modified_file(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.commands_dir("opencode") / "cmd.md"
        target.write_text("LOCAL\n", encoding="utf-8")

        result = self.fx.run("--uninstall", "--force")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(target.exists())

    def test_uninstall_one_agent_leaves_others(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)

        result = self.fx.run("--uninstall", "--agent", "claude")
        self.assertEqual(0, result.returncode, result.stderr)

        self.assertFalse(self.fx.rules("claude").exists())
        self.assertTrue(self.fx.rules("opencode").is_file())
        self.assertFalse((self.fx.commands_dir("claude") / "cmd.md").exists())
        self.assertTrue((self.fx.commands_dir("opencode") / "cmd.md").is_file())
        self.assertTrue((self.fx.skill(harness.SKILL_DIRS[0], "alpha") / "SKILL.md").is_file())


class RestoreTests(InstallerTestCase):
    def test_uninstall_then_restore_round_trip(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        rules_before = self.fx.rules("opencode").read_bytes()
        command_before = (self.fx.commands_dir("opencode") / "cmd.md").read_bytes()
        skill_before = (self.fx.skill(SKILL_PRIMARY, "alpha") / "SKILL.md").read_bytes()

        self.assertEqual(0, self.fx.run("--uninstall").returncode)
        self.assertFalse(self.fx.manifest_file().exists())
        self.assertFalse(self.fx.rules("opencode").exists())
        self.assertFalse((self.fx.commands_dir("opencode") / "cmd.md").exists())

        result = self.fx.run("--restore", "latest")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(rules_before, self.fx.rules("opencode").read_bytes())
        self.assertEqual(
            command_before,
            (self.fx.commands_dir("opencode") / "cmd.md").read_bytes(),
        )
        self.assertEqual(
            skill_before,
            (self.fx.skill(SKILL_PRIMARY, "alpha") / "SKILL.md").read_bytes(),
        )
        self.assertTrue(self.fx.manifest_file().is_file())


class CheckTests(InstallerTestCase):
    @staticmethod
    def _entries(output: str, label: str) -> list[str]:
        prefix = f"  {label}"
        return [line.split(None, 1)[1].strip() for line in output.splitlines() if line.startswith(f"{prefix} ")]

    def test_clean_install_reports_ok_integrity(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        result = self.fx.run("--check")
        self.assertEqual(0, result.returncode, result.stdout)
        self.assertIn("repository", result.stdout)
        self.assertIn("integrity", result.stdout)
        self.assertIn("status     ok", result.stdout)
        self.assertEqual([], self._entries(result.stdout, "modified"))
        self.assertEqual([], self._entries(result.stdout, "missing"))
        self.assertEqual([], self._entries(result.stdout, "unexpected"))
        self.assertEqual([], self._entries(result.stdout, "obsolete"))
        self.assertIn("synchronization\n  status     ok", result.stdout)

    def test_check_detects_unsynced_content_without_changing_installation(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        self.fx.set_doc("rules.md", "# Revised rules\n")
        self.fx.set_command("cmd.md", "revised command\n")
        self.fx.set_skill("alpha", {"SKILL.md": "revised skill\n"})
        before = harness.snapshot(self.fx.home, harness.INSTALL_TARGETS)

        result = self.fx.run("--check")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertIn("integrity\n  status     ok", result.stdout)
        self.assertIn("synchronization\n", result.stdout)
        self.assertIn("status     sync required", result.stdout)
        expected = [
            *[self.fx.rules(agent) for agent in harness.RULE_PATHS],
            *[self.fx.commands_dir(agent) / "cmd.md" for agent in harness.COMMAND_DIRS],
            *[self.fx.skill(root, "alpha") / "SKILL.md" for root in harness.SKILL_DIRS],
        ]
        self.assertCountEqual([str(p) for p in expected], self._entries(result.stdout, "outdated"))
        self.assertEqual(before, harness.snapshot(self.fx.home, harness.INSTALL_TARGETS))
        self.assertEqual(0, self.fx.run().returncode)
        self.assertEqual(0, self.fx.run("--check").returncode)

    def test_check_detects_new_files_only_for_installed_targets(self) -> None:
        self.assertEqual(0, self.fx.run("--agent", "opencode").returncode)
        self.fx.set_command("new.md", "new command\n")
        self.fx.set_skill("beta", {"SKILL.md": "skill\n", "notes.md": "notes\n"})

        result = self.fx.run("--check")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertCountEqual(
            [
                str(self.fx.commands_dir("opencode") / "new.md"),
                str(self.fx.skill(SKILL_PRIMARY, "beta") / "SKILL.md"),
                str(self.fx.skill(SKILL_PRIMARY, "beta") / "notes.md"),
            ],
            self._entries(result.stdout, "new"),
        )
        self.assertEqual(0, self.fx.run("--agent", "opencode").returncode)
        self.assertEqual(0, self.fx.run("--check").returncode)

    def test_check_detects_stale_targets_after_partial_sync(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        self.fx.set_doc("rules.md", "Updated\n")
        self.assertEqual(0, self.fx.run("--agent", "claude").returncode)
        result = self.fx.run("--check")
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertCountEqual(
            [str(self.fx.rules(agent)) for agent in ("opencode", "codex", "pi")],
            self._entries(result.stdout, "outdated"),
        )

    def test_check_before_install_is_not_ok(self) -> None:
        result = self.fx.run("--check")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("not installed", result.stdout)

    def test_check_identifies_exact_modified_file(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        target = self.fx.commands_dir("opencode") / "cmd.md"
        target.write_text("LOCAL EDIT\n", encoding="utf-8")

        result = self.fx.run("--check")
        self.assertNotEqual(0, result.returncode)
        modified = self._entries(result.stdout, "modified")
        self.assertEqual(1, len(modified))
        self.assertTrue(modified[0].endswith(".config/opencode/commands/cmd.md"))
        self.assertIn("drift detected", result.stdout)

    def test_check_identifies_missing_file(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        (self.fx.skill(SKILL_PRIMARY, "alpha") / "SKILL.md").unlink()

        result = self.fx.run("--check")
        self.assertNotEqual(0, result.returncode)
        missing = self._entries(result.stdout, "missing")
        self.assertTrue(any(path.endswith(".agents/skills/alpha/SKILL.md") for path in missing))
        self.assertIn("drift detected", result.stdout)

    def test_check_identifies_obsolete_artifact(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        self.fx.remove_command("cmd.md")

        result = self.fx.run("--check")
        self.assertNotEqual(0, result.returncode)
        obsolete = self._entries(result.stdout, "obsolete")
        self.assertEqual(4, len(obsolete))
        self.assertTrue(all(path.endswith("cmd.md") for path in obsolete))

    def test_check_identifies_unexpected_artifact(self) -> None:
        self.assertEqual(0, self.fx.run("--agent", "opencode").returncode)
        claude = self.fx.rules("claude")
        claude.parent.mkdir(parents=True, exist_ok=True)
        claude.write_text(
            BLOCK_BEGIN + "\n# Rules\n\nBody.\n" + BLOCK_END + "\n",
            encoding="utf-8",
        )

        result = self.fx.run("--check")
        self.assertNotEqual(0, result.returncode)
        unexpected = self._entries(result.stdout, "unexpected")
        self.assertTrue(any(path.endswith(".claude/CLAUDE.md") for path in unexpected))

    def test_check_reports_repository_and_integrity_separately(self) -> None:
        self.assertEqual(0, self.fx.run().returncode)
        result = self.fx.run("--check")
        self.assertIn("repository", result.stdout)
        self.assertIn("integrity", result.stdout)
        self.assertLess(result.stdout.index("repository"), result.stdout.index("integrity"))


if __name__ == "__main__":
    unittest.main()
