#!/usr/bin/env python3
"""文档与版本自检：版本号一致、SKILL.md 链接存在、single 角色变体有标注。

运行：python -m unittest discover -s skills/agent-workspace/tests -v
只读；不碰临时目录以外的任何状态。
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
REPO = SKILL.parent.parent
PLUGIN = REPO / "plugin.json"
CHANGELOG = REPO / "CHANGELOG.md"
SKILL_MD = SKILL / "SKILL.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class DocsCase(unittest.TestCase):
    def test_versions_match(self):
        plugin = json.loads(read(PLUGIN))["version"]
        front = re.search(r"^---\n(.+?)\n---\n", read(SKILL_MD), re.S)
        self.assertIsNotNone(front, "SKILL.md 缺 frontmatter")
        skill_version = re.search(r"^\s+version:\s*(\S+)\s*$", front.group(1), re.M)
        self.assertIsNotNone(skill_version, "SKILL.md metadata.version 缺失")
        changelog = re.search(r"^## \[(\d+\.\d+\.\d+)\]", read(CHANGELOG), re.M)
        self.assertIsNotNone(changelog, "CHANGELOG 缺版本标题")
        self.assertEqual(plugin, skill_version.group(1),
                         "plugin.json 与 SKILL.md 版本不一致")
        self.assertEqual(plugin, changelog.group(1),
                         "plugin.json 与 CHANGELOG 最新版本不一致")

    def test_skill_links_exist(self):
        text = read(SKILL_MD)
        refs = set(re.findall(r"\((references/[^)\s]+)\)", text))
        refs |= set(re.findall(r"`(references/[^`\s]+)`", text))
        missing = sorted(r for r in refs if not (SKILL / r).exists())
        self.assertEqual(missing, [], "SKILL.md 引用了不存在的文件")

    def test_bug_registry_docs_and_templates(self):
        for rel in (
            "references/global/bugs.md",
            "assets/templates/buglist.md.tpl",
            "assets/templates/bug.md.tpl",
        ):
            self.assertTrue((SKILL / rel).is_file(), "缺少 %s" % rel)
        bug = read(SKILL / "assets/templates" / "bug.md.tpl")
        for field in ("级别", "状态", "关联 REQ", "found_in", "复现", "验证"):
            self.assertIn(field, bug)

    def test_single_role_variants_declared(self):
        root_roles = {p.stem for p in (SKILL / "references" / "roles").glob("*.md")}
        variants = sorted((SKILL / "references" / "single" / "roles").glob("*.md"))
        self.assertTrue(variants, "缺少 single 角色变体")
        stray = [p.name for p in variants if p.stem not in root_roles]
        self.assertEqual(stray, [], "single 变体没有对应的通用角色文档")
        for path in variants:
            self.assertIn("single 变体", read(path).split("\n\n")[1],
                          "%s 缺 'single 变体' 标注" % path.name)


if __name__ == "__main__":
    unittest.main()
