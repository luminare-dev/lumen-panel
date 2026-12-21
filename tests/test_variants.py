"""Tests for the two theme variants, Lumen and Lumen Dark: what each build holds, that the two stay
fully separate on disk (folders, staging names, backups, locks, holds, Twig cache entries), and the
Pro boundary of Lumen Dark (it never enables or unlocks the panel's own dark mode, has no dark-mode
switch and loads none of its dark stylesheets or images).

Everything runs against a fake KeyHelp tree in a temporary folder (tests/fakekeyhelp.py).
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "generator"))
sys.path.insert(0, str(ROOT / "tests"))

import fakekeyhelp as fk  # noqa: E402
from test_generator import Env, lines  # noqa: E402 (Env has no tests of its own)
from lumen_panel import cli, variants  # noqa: E402
from lumen_panel import install as inst  # noqa: E402
from lumen_panel.build import BuildError, asset_hash, build, theme_assets  # noqa: E402
from lumen_panel.patches import PatchError, load_patches, patch_files, patch_set_sha256  # noqa: E402
from lumen_panel.twig import asset_references  # noqa: E402
from lumen_panel.variants import LUMEN, LUMEN_DARK, PRO_DARK_MODE_MARKERS, VARIANTS  # noqa: E402
from lumen_panel.verify import verify  # noqa: E402

STYLES = ROOT / "src" / "styles"
DIST = ROOT / "dist" / "assets"
# A Twig assignment to the panel's dark-mode switch ({% set _app.theme.is_dark_mode = ... %} and the
# like), or a theme setting that claims a dark mode.
FORCE_RE = re.compile(r"\{%-?\s*set\s[^%]*\b(?:is_dark_mode|has_dark_mode)\b")


def dark_stylesheets(src: str) -> list[str]:
    """Every default-theme stylesheet a template can load that is one of its dark builds."""
    return [r for base in ("default", "bulma") for r in asset_references(src, base)
            if r.startswith("assets/css/") and "-dark" in r]


class VariantDefinitionTest(unittest.TestCase):
    def test_the_two_variants(self):
        self.assertEqual(list(VARIANTS), ["lumen", "lumen-dark"])
        self.assertIs(variants.DEFAULT_VARIANT, LUMEN)
        self.assertEqual((LUMEN.dir_name, LUMEN.display_name, LUMEN.has_dark_mode), ("lumen", "Lumen", True))
        self.assertEqual((LUMEN_DARK.dir_name, LUMEN_DARK.display_name, LUMEN_DARK.has_dark_mode),
                         ("lumen-dark", "Lumen Dark", False))
        for v in VARIANTS.values():
            self.assertNotIn("KeyHelp", v.display_name)
            self.assertNotIn("KeyHelp", v.dir_name)
            self.assertIn("Not affiliated with or endorsed by Keyweb AG", v.description)
            self.assertTrue(v.screenshot_file.is_file(), v.screenshot_file)

    def test_lumen_dark_says_it_is_not_the_pro_dark_mode(self):
        self.assertIn("not the dark mode of KeyHelp Pro", LUMEN_DARK.description)
        self.assertIn("does not enable or unlock it, has no dark-mode switch", LUMEN_DARK.description)
        self.assertIn("standard light stylesheet", LUMEN_DARK.description)

    def test_names_never_overlap(self):
        """No prefix of one variant matches a folder of the other: leftovers stay with their variant."""
        names = [LUMEN.dir_name, LUMEN_DARK.dir_name]
        for v in VARIANTS.values():
            others = [o for o in VARIANTS.values() if o is not v]
            for o in others:
                for prefix in v.leftover_prefixes:
                    for folder in (o.staging_prefix + "20261021T000000000000Z", o.parking_prefix + "x"):
                        self.assertFalse(folder.startswith(prefix), (prefix, folder))
            self.assertFalse({"default", "bulma"} & set(names))
        self.assertEqual(set(LUMEN.stylesheets) & set(LUMEN_DARK.stylesheets), set())

    def test_the_folder_defaults_to_the_variant_name(self):
        """The theme folder (the theme id the panel stores) is the --variant value unless a variant
        names another folder; staging and parking names follow the folder."""
        for v in VARIANTS.values():
            self.assertEqual(v.dir_name, v.name)
        other = dataclasses.replace(LUMEN_DARK, folder="lumennight")
        self.assertEqual((other.name, other.dir_name), ("lumen-dark", "lumennight"))
        self.assertEqual(other.leftover_prefixes, (".lumennight-staging-", ".lumennight-previous-"))

    def test_backup_folders_and_cli_args(self):
        root = Path("/root/backups/lumen-panel")
        self.assertEqual(LUMEN.backup_root(root), root, "Lumen keeps the backup folder it always had")
        self.assertEqual(LUMEN_DARK.backup_root(root), root / "lumen-dark")
        self.assertEqual(LUMEN.cli_args, "")
        self.assertEqual(LUMEN_DARK.cli_args, " --variant lumen-dark")


class PatchSetTest(unittest.TestCase):
    def test_overlay_replaces_by_name_and_adds(self):
        base = [s for s, _ in patch_files(fk.PATCHES)]
        dark = [s for s, _ in patch_files(fk.PATCHES, "lumen-dark")]
        self.assertTrue(all("/" not in s for s in base))
        self.assertIn("lumen-dark/10-base-stylesheet.json", dark)
        self.assertNotIn("10-base-stylesheet.json", dark)
        self.assertIn("20-base-island-block.json", dark, "shared patches stay single-sourced")
        self.assertIn("30-intern-island.json", dark)
        self.assertEqual([Path(s).name for s in dark], sorted(Path(s).name for s in dark), "applied in name order")
        ids = [p.id for p in load_patches(fk.PATCHES, "lumen-dark")]
        self.assertEqual(len(ids), len(set(ids)))
        for wanted in ("night-default-stylesheet", "night-color-scheme", "night-theme-color", "night-html-class",
                       "night-body-class"):
            self.assertIn(wanted, ids)

    def test_lumen_patch_hash_is_the_one_from_before_the_folder_token(self):
        """Lumen's patch-set hash covers patches/*.json only, with @@LUMEN_THEME_DIR@@ written out
        as 'lumen': the hash the same set had before the token existed, so a Lumen installed then is
        not rebuilt for the token alone. Any other edit still changes it."""
        digest = hashlib.sha256()
        for path in sorted(fk.PATCHES.glob("*.json")):
            data = path.read_bytes().replace(b"@@LUMEN_THEME_DIR@@", b"lumen")
            digest.update(path.name.encode() + b"\0" + hashlib.sha256(data).digest())
        lumen = patch_set_sha256(fk.PATCHES, theme_dir="lumen")
        self.assertEqual(lumen, digest.hexdigest())
        self.assertNotEqual(patch_set_sha256(fk.PATCHES, "lumen-dark", theme_dir="lumen-dark"), lumen)
        with tempfile.TemporaryDirectory() as tmp:
            patches = Path(tmp) / "patches"
            shutil.copytree(fk.PATCHES, patches)
            shared = patches / "30-intern-island.json"
            self.assertIn("@@LUMEN_THEME_DIR@@", shared.read_text(encoding="utf-8"))
            shared.write_text(shared.read_text(encoding="utf-8").replace("@@LUMEN_THEME_DIR@@", "lumen"),
                              encoding="utf-8")
            self.assertEqual(patch_set_sha256(patches, theme_dir="lumen"), lumen)
            self.assertNotEqual(patch_set_sha256(patches, "lumen-dark", theme_dir="lumen-dark"),
                                patch_set_sha256(fk.PATCHES, "lumen-dark", theme_dir="lumen-dark"),
                                "for Lumen Dark the literal 'lumen' is a change")
            shared.write_text(shared.read_text(encoding="utf-8") + " ", encoding="utf-8")
            self.assertNotEqual(patch_set_sha256(patches, theme_dir="lumen"), lumen)

    def test_missing_overlay_fails_loudly(self):
        with self.assertRaises(PatchError):
            load_patches(fk.PATCHES, "no-such-variant")

    def test_theme_paths_use_the_folder_token(self):
        """A path to the theme's own files never names a folder: one variant must never load the
        other's files (they are installed and removed independently)."""
        for v in VARIANTS.values():
            for p in load_patches(fk.PATCHES, v.patch_overlay):
                self.assertNotRegex(p.text, r"/theme/lumen", f"{p.source}: use /theme/@@LUMEN_THEME_DIR@@/")


class ProBoundaryTest(Env):
    """Lumen Dark is a dark design of its own on top of the panel's standard (light) stylesheet:
    it never loads the default theme's dark stylesheets, never sets the dark-mode switch and never
    uses the 'dark/' images. These checks fail if any of that changes."""

    def test_lumen_dark_patch_texts_never_use_the_dark_mode(self):
        for p in load_patches(fk.PATCHES, LUMEN_DARK.patch_overlay):
            for m in PRO_DARK_MODE_MARKERS:
                self.assertNotIn(m, p.text, f"{p.source} [{p.id}]")
            self.assertNotRegex(p.text, FORCE_RE)

    def test_built_lumen_dark_never_loads_a_dark_stylesheet_or_sets_the_switch(self):
        out = build(self.kh, self.tmp / "lumen-dark", variant=LUMEN_DARK, assets_dir=self.assets,
                    screenshot_fallback=self.shot).out_dir
        settings = json.loads((out / "_settings.json").read_text(encoding="utf-8"))
        self.assertIs(settings["has_dark_mode"], False)
        self.assertIn('"has_dark_mode": false', (out / "_settings.json").read_text(encoding="utf-8"))
        for twig in (out / "templates").rglob("*.twig"):
            text = twig.read_text(encoding="utf-8")
            self.assertEqual(dark_stylesheets(text), [], twig)
            self.assertNotRegex(text, FORCE_RE, twig)
        base = (out / "templates" / "layout" / "base.twig").read_text(encoding="utf-8")
        self.assertIn(self.base_url + "/assets/css/style{{ _app.text_direction == 'rtl' ? '-rtl' }}.css", base)
        self.assertEqual([r for r in asset_references(base, self.layout) if r.startswith("assets/css/")],
                         ["assets/css/style-rtl.css", "assets/css/style.css"])
        report = verify(out, self.kh)
        self.assertTrue(report.ok, report.errors)
        self.assertTrue(any(p.startswith("pro boundary") for p in report.passed), report.passed)

    def test_verify_catches_a_dark_stylesheet_and_a_dark_mode_patch(self):
        patches = self.tmp / "patches"
        shutil.copytree(fk.PATCHES, patches)
        sneaky = patches / "lumen-dark" / "13-night-html-class.json"
        data = json.loads(sneaky.read_text(encoding="utf-8"))
        data["text"] = data["text"].replace('class="lumen-night"', "class=\"{{ _app.theme.is_dark_mode ? 'x' }}\"")
        sneaky.write_text(json.dumps(data), encoding="utf-8")
        out = build(self.kh, self.tmp / "lumen-dark", variant=LUMEN_DARK, patches_dir=patches, assets_dir=self.assets,
                    screenshot_fallback=self.shot).out_dir
        errors = "\n".join(verify(out, self.kh).errors)
        self.assertIn("night-html-class: its text uses is_dark_mode", errors)

        good = build(self.kh, self.tmp / "again" / "lumen-dark", variant=LUMEN_DARK, assets_dir=self.assets,
                     screenshot_fallback=self.shot).out_dir
        extra = good / "templates" / "layout" / "views.twig"
        extra.write_text(f"<link href=\"{self.base_url}/assets/css/style{{{{ _app.theme.is_dark_mode ? '-dark' }}}}.css\">",
                         encoding="utf-8")
        errors = "\n".join(verify(good).errors)
        self.assertIn(f"can load the default theme's dark stylesheet theme/{self.layout}/assets/css/style-dark.css", errors)

    def test_lumen_dark_patches_add_no_dark_mode_branch(self):
        """The panel's own templates keep their dark-mode branches where Lumen Dark leaves them
        (unpatched files, or an anchor an insert_after patch keeps); Lumen Dark's patches only ever
        remove such branches, never add one. On a panel that never reports dark mode for this theme
        those branches stay unused."""
        out = build(self.kh, self.tmp / "lumen-dark", variant=LUMEN_DARK, assets_dir=self.assets,
                    screenshot_fallback=self.shot).out_dir
        manifest = json.loads((out / "_lumen_build.json").read_text(encoding="utf-8"))
        dark_images = re.compile(r"(?<![\w-])dark/")
        for rel in manifest["patched_files"]:
            built = (out / "templates" / rel).read_text(encoding="utf-8")
            original = (self.base / "templates" / rel).read_text(encoding="utf-8")
            self.assertLessEqual(built.count("is_dark_mode"), original.count("is_dark_mode"), rel)
            self.assertLessEqual(len(dark_images.findall(built)), len(dark_images.findall(original)), rel)
            self.assertEqual(dark_images.findall(built), [], f"{rel}: every logo is lumen-panel's own")
        base = (out / "templates" / "layout" / "base.twig").read_text(encoding="utf-8")
        self.assertEqual(base.count("is_dark_mode"), 1, "only the panel's own body class, kept by night-body-class")

    def test_lumen_dark_css_never_uses_the_panel_dark_assets(self):
        """lumen-night.css is index.css + the dark tokens + night.css (+ rtl.css): none of them may
        load or name the default theme's dark stylesheets or its 'dark/' images."""
        sources = sorted(STYLES.rglob("*.css"))
        built = sorted(DIST.glob("lumen-night*.css")) if DIST.is_dir() else []
        self.assertTrue(sources)
        for path in sources + built:
            css = path.read_text(encoding="utf-8")
            for needle in ("style-dark", "img/dark", "/theme/bulma/", "/theme/default/", "is_dark_mode",
                           "has_dark_mode"):
                self.assertNotIn(needle, css, f"{path.relative_to(ROOT)}: {needle}")


class BuildTest(Env):
    def test_lumen_dark_build(self):
        out = build(self.kh, self.tmp / "lumen-dark", variant=LUMEN_DARK, assets_dir=self.assets,
                    screenshot_fallback=self.shot).out_dir
        settings = json.loads((out / "_settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["name"], "Lumen Dark")
        self.assertEqual(settings["description"], LUMEN_DARK.description)
        self.assertEqual(settings["path_to_templates"], "templates/")
        manifest = json.loads((out / "_lumen_build.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["variant"], "lumen-dark")
        self.assertEqual(manifest["substitutions"]["LUMEN_THEME_DIR"], "lumen-dark")
        self.assertEqual(manifest["patches_sha256"], patch_set_sha256(fk.PATCHES, "lumen-dark", theme_dir="lumen-dark"))
        css = sorted(p.name for p in (out / "assets" / "css").glob("*.css"))
        self.assertEqual(css, ["lumen-night-rtl.css", "lumen-night.css"], "only Lumen Dark's stylesheets")
        self.assertTrue((out / "assets" / "js" / "lumen-island.js").is_file())
        self.assertIn("always dark", (out / "LUMEN-README.txt").read_text(encoding="utf-8"))
        self.assertIn("sync --variant lumen-dark", (out / "LUMEN-README.txt").read_text(encoding="utf-8"))
        base = (out / "templates" / "layout" / "base.twig").read_text(encoding="utf-8")
        self.assertIn('<html class="lumen-night" lang=', base)
        self.assertRegex(base, r"<body class=\"[^\"]*\{# lumen-panel:night-body-class #\} lumen-night\">")
        self.assertIn('<meta name="color-scheme" content="dark">', base)
        self.assertIn('<meta name="theme-color" content="#0A1224">', base)
        self.assertEqual(asset_references(base, "lumen-dark"), ["assets/css/lumen-night-rtl.css", "assets/css/lumen-night.css"])
        self.assertEqual(asset_references(base, "lumen"), [])
        for rel in ("layout/intern.twig", "layout/extern.twig", "layout/popup.twig"):
            text = (out / "templates" / rel).read_text(encoding="utf-8")
            self.assertNotIn("-light.svg", text, rel)
            self.assertEqual(asset_references(text, "lumen"), [], rel)
            for ref in asset_references(text, "lumen-dark"):
                self.assertTrue(ref.endswith("-dark.svg") or ref == "assets/js/lumen-island.js", ref)
        self.assertTrue(verify(out, self.kh).ok)
        self.assertTrue(verify(out).ok)
        self.assertTrue(verify(out, self.kh, variant=LUMEN_DARK).ok)

    def test_lumen_build_takes_only_its_own_stylesheets(self):
        out = self.build_to(self.tmp / "lumen").out_dir
        css = sorted(p.name for p in (out / "assets" / "css").glob("*.css"))
        self.assertEqual(css, ["lumen-dark-rtl.css", "lumen-dark.css", "lumen-rtl.css", "lumen.css"])
        manifest = json.loads((out / "_lumen_build.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["variant"], "lumen")
        self.assertNotIn("lumen-night", (out / "templates" / "layout" / "base.twig").read_text(encoding="utf-8"))

    def test_asset_hash_covers_only_the_variants_files(self):
        lumen, dark = asset_hash(self.assets, LUMEN), asset_hash(self.assets, LUMEN_DARK)
        self.assertNotEqual(lumen, dark)
        night = self.assets / "lumen-night.css"
        night.write_text(night.read_text(encoding="utf-8") + "a{}\n", encoding="utf-8")
        self.assertEqual(asset_hash(self.assets, LUMEN), lumen, "Lumen does not change with Lumen Dark's CSS")
        self.assertNotEqual(asset_hash(self.assets, LUMEN_DARK), dark)
        self.assertNotIn("lumen.css", theme_assets(self.assets, LUMEN_DARK))
        self.assertNotIn("lumen-night.css", theme_assets(self.assets, LUMEN))

    def test_assets_of_lumen_dark_are_required_and_strays_still_stop(self):
        (self.assets / "lumen-night-rtl.css").unlink()
        with self.assertRaises(BuildError) as ctx:
            build(self.kh, self.tmp / "lumen-dark", variant=LUMEN_DARK, assets_dir=self.assets,
                  screenshot_fallback=self.shot)
        self.assertIn("lumen-night-rtl.css", str(ctx.exception))
        self.build_to(self.tmp / "lumen")   # Lumen does not need Lumen Dark's files
        (self.assets / "lumen-other.css").write_text("x", encoding="utf-8")
        with self.assertRaises(BuildError) as ctx:
            self.build_to(self.tmp / "lumen2")
        self.assertIn("lumen-other.css", str(ctx.exception))

    def test_verify_keeps_the_variants_apart(self):
        out = build(self.kh, self.tmp / "x" / "lumen-dark", variant=LUMEN_DARK, assets_dir=self.assets,
                    screenshot_fallback=self.shot).out_dir
        self.assertIn("a build of 'Lumen Dark', expected 'Lumen'", "\n".join(verify(out, variant=LUMEN).errors))
        wrong_folder = self.tmp / "y" / "lumen"
        shutil.copytree(out, wrong_folder)
        self.assertIn("the folder of 'Lumen' holds a build of 'Lumen Dark'", "\n".join(verify(wrong_folder).errors))
        intern = out / "templates" / "layout" / "intern.twig"
        intern.write_text(intern.read_text(encoding="utf-8") + '<img src="/theme/lumen/assets/brand/x.svg">',
                          encoding="utf-8")
        self.assertIn("refers to theme/lumen/assets/brand/x.svg, the folder of 'Lumen'",
                      "\n".join(verify(out).errors))
        settings = out / "_settings.json"
        data = json.loads(settings.read_text(encoding="utf-8"))
        data["has_dark_mode"] = True
        settings.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("_settings.json: unexpected or missing has_dark_mode", "\n".join(verify(out).errors))


class SeparationTest(Env):
    """Both variants in one panel: every command touches only its own variant."""

    def setUp(self):
        super().setUp()
        self.dark = inst.Options(assets_dir=self.assets, screenshot_fallback=self.shot,
                                 backup_root=self.tmp / "backups", owner="", variant=LUMEN_DARK)
        self.dark_theme = self.kh / "theme" / "lumen-dark"
        self.backups = self.tmp / "backups"

    def at(self, suffix: str):
        # "x" never occurs in a real timestamp, so a glob for "*x3Z" can not match a backup made at a real time
        return mock.patch.object(inst, "timestamp", return_value=inst.timestamp()[:-1] + "x" + suffix)

    def theme_dirs(self) -> list[str]:
        return sorted(p.name for p in (self.kh / "theme").iterdir())

    def test_both_installed_side_by_side(self):
        with self.at("1Z"):
            code, out = lines(inst.install, self.kh, options=self.options)
        self.assertEqual(code, 0, out)
        with self.at("2Z"):
            code, out = lines(inst.install, self.kh, options=self.dark)
        self.assertEqual(code, 0, out)
        self.assertIn("select 'Lumen Dark' and save", out)
        self.assertIn("uninstall --variant lumen-dark --keyhelp", out)
        self.assertEqual(self.theme_dirs(), [self.layout, "lumen", "lumen-dark"])
        self.assertTrue(verify(self.lumen, self.kh).ok)
        self.assertTrue(verify(self.dark_theme, self.kh).ok)
        self.assertEqual(json.loads((self.lumen / "_settings.json").read_text())["name"], "Lumen")
        self.assertEqual(json.loads((self.dark_theme / "_settings.json").read_text())["name"], "Lumen Dark")
        # own backup folders, own locks
        self.assertTrue((self.backups / ".lock").is_file())
        self.assertTrue((self.backups / "lumen-dark" / ".lock").is_file())
        self.assertTrue(any(p.name.endswith("2Z") for p in (self.backups / "lumen-dark").iterdir()))
        self.assertFalse(any(p.name.endswith("2Z") for p in self.backups.iterdir()))
        self.assertEqual((self.backups / "lumen-dark").stat().st_mode & 0o777, 0o700)
        # ROLLBACK.txt of Lumen Dark always names the variant
        text = next((self.backups / "lumen-dark").glob("*/ROLLBACK.txt")).read_text(encoding="utf-8")
        for line in text.splitlines():
            if "python3 -m lumen_panel" in line:
                self.assertIn("--variant lumen-dark", line)

    def test_cache_leftovers_and_reinstall_stay_with_their_variant(self):
        self.assertEqual(lines(inst.install, self.kh, options=self.options)[0], 0)
        self.assertEqual(lines(inst.install, self.kh, options=self.dark)[0], 0)
        lumen_entry = fk.compiled_entry(self.cache, "aa" + "1" * 30, f"{self.lumen.resolve()}/templates/layout/base.twig")
        dark_entry = fk.compiled_entry(self.cache, "ab" + "2" * 30,
                                       f"{self.dark_theme.resolve()}/templates/layout/base.twig")
        dark_rel = fk.compiled_entry(self.cache, "ac" + "3" * 30, "theme/lumen-dark/templates/layout/intern.twig")
        bulma_entry = fk.compiled_entry(self.cache, "ad" + "4" * 30, f"{self.base.resolve()}/templates/layout/base.twig")
        for name in (".lumen-staging-20261021T030000000000Z", ".lumen-dark-staging-20261021T030000000000Z"):
            (self.kh / "theme" / name).mkdir()
        fk.set_version(self.kh, self.newer(5))
        with self.at("3Z"):
            code, out = lines(inst.install, self.kh, options=self.dark)
        self.assertEqual(code, 0, out)
        self.assertFalse(dark_entry.exists())
        self.assertFalse(dark_rel.exists())
        self.assertTrue(lumen_entry.exists(), "Lumen's compiled templates stay")
        self.assertTrue(bulma_entry.exists())
        self.assertIn(".lumen-staging-20261021T030000000000Z", self.theme_dirs(), "Lumen's leftover stays")
        self.assertNotIn(".lumen-dark-staging-20261021T030000000000Z", self.theme_dirs())
        saved = next((self.backups / "lumen-dark").glob("*x3Z"))
        self.assertTrue((saved / "lumen-dark" / "_settings.json").is_file())
        self.assertEqual(len(list((saved / "twig-cache").rglob("*.php"))), 2)
        self.assertTrue((saved / "stale" / ".lumen-dark-staging-20261021T030000000000Z").is_dir())
        self.assertEqual(json.loads((self.lumen / "_settings.json").read_text())["lumen_base_version"], self.version,
                         "Lumen is not rebuilt by a Lumen Dark install")

    def test_hold_rollback_and_check_update_are_per_variant(self):
        self.assertEqual(lines(inst.install, self.kh, options=self.options)[0], 0)
        with self.at("4Z"):
            self.assertEqual(lines(inst.install, self.kh, options=self.dark)[0], 0)
        first_dark = next((self.backups / "lumen-dark").glob("*x4Z"))
        fk.set_version(self.kh, self.newer(3))
        with self.at("5Z"):
            self.assertEqual(lines(inst.install, self.kh, options=self.dark)[0], 0)
        second_dark = next((self.backups / "lumen-dark").glob("*x5Z"))
        # a Lumen Dark backup never goes back as Lumen, and the other way round
        with self.assertRaises(inst.InstallError) as ctx:
            inst.rollback(self.kh, second_dark, options=self.options, out=lambda _l: None)
        self.assertIn("no saved Lumen theme here", str(ctx.exception))
        with self.assertRaises(inst.InstallError) as ctx:
            inst.rollback(self.kh, second_dark / "lumen-dark", options=self.options, out=lambda _l: None)
        self.assertIn("a saved 'Lumen Dark' theme, not 'Lumen'", str(ctx.exception))
        code, out = lines(inst.rollback, self.kh, second_dark, options=self.dark)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((self.dark_theme / "_settings.json").read_text())["lumen_base_version"], self.version)
        self.assertTrue((self.backups / "lumen-dark" / "HOLD").is_file())
        self.assertFalse((self.backups / "HOLD").exists(), "Lumen is not held")
        code, out = lines(inst.check_update, self.kh, options=self.dark)
        self.assertEqual(code, inst.EXIT_REBUILD_NEEDED)
        self.assertIn("run install --variant lumen-dark to resume", out)
        code, out = lines(inst.sync, self.kh, options=self.dark)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads((self.dark_theme / "_settings.json").read_text())["lumen_base_version"], self.version,
                         "the held variant is not rebuilt")
        code, out = lines(inst.sync, self.kh, options=self.options)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((self.lumen / "_settings.json").read_text())["lumen_base_version"], self.newer(3),
                         "Lumen still follows the panel")
        self.assertEqual(lines(inst.release, self.dark)[0], 0)
        self.assertFalse((self.backups / "lumen-dark" / "HOLD").exists())
        self.assertTrue(first_dark.is_dir())

    def test_check_update_compares_each_variants_assets_and_patches(self):
        self.assertEqual(lines(inst.install, self.kh, options=self.options)[0], 0)
        self.assertEqual(lines(inst.install, self.kh, options=self.dark)[0], 0)
        self.assertEqual(lines(inst.check_update, self.kh, options=self.options)[0], 0)
        code, out = lines(inst.check_update, self.kh, options=self.dark)
        self.assertEqual(code, 0, out)
        self.assertIn(f"up to date (Lumen Dark, default theme {self.version}", out)
        night = self.assets / "lumen-night.css"
        night.write_text(night.read_text(encoding="utf-8") + "a{}\n", encoding="utf-8")
        self.assertEqual(lines(inst.check_update, self.kh, options=self.options)[0], 0)
        code, out = lines(inst.check_update, self.kh, options=self.dark)
        self.assertEqual(code, inst.EXIT_REBUILD_NEEDED)
        self.assertIn("built assets changed", out)
        self.assertEqual(lines(inst.sync, self.kh, options=self.dark)[0], 0)
        patches = self.tmp / "patches"
        shutil.copytree(fk.PATCHES, patches)
        overlay = patches / "lumen-dark" / "12-night-color-scheme.json"
        overlay.write_text(overlay.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        for opts, want in ((self.options, 0), (self.dark, inst.EXIT_REBUILD_NEEDED)):
            code, out = lines(inst.check_update, self.kh, options=inst.Options(
                patches_dir=patches, assets_dir=self.assets, backup_root=self.backups, variant=opts.variant))
            self.assertEqual(code, want, out)

    def test_uninstall_one_keeps_the_other(self):
        self.assertEqual(lines(inst.install, self.kh, options=self.options)[0], 0)
        self.assertEqual(lines(inst.install, self.kh, options=self.dark)[0], 0)
        page = f'<link href="{self.base_url}/assets/css/style.css?1"><link href="/theme/lumen-dark/assets/lumen-night.css?v=1">'.encode()

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with mock.patch("urllib.request.urlopen", return_value=Resp(page)):
            self.assertIs(inst.detect_active("https://panel.example.org/", variant=LUMEN_DARK), True)
        with mock.patch("urllib.request.urlopen", return_value=Resp(page)):
            self.assertIs(inst.detect_active("https://panel.example.org/", variant=LUMEN), False)
        with mock.patch("urllib.request.urlopen", return_value=Resp(page)):
            code, out = lines(inst.uninstall, self.kh, options=self.dark, panel_url="https://panel.example.org/")
        self.assertEqual(code, inst.EXIT_ACTIVE)
        self.assertIn("still loads the Lumen Dark stylesheet", out)
        with self.at("6Z"):
            code, out = lines(inst.uninstall, self.kh, options=self.dark, confirmed=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.theme_dirs(), [self.layout, "lumen"])
        self.assertTrue(verify(self.lumen, self.kh).ok)
        backup = next((self.backups / "lumen-dark").glob("*x6Z"))
        self.assertTrue((backup / "lumen-dark" / "_settings.json").is_file())
        self.assertIn("rollback --variant lumen-dark", (backup / "ROLLBACK.txt").read_text(encoding="utf-8"))
        code, out = lines(inst.check_update, self.kh, options=self.dark)
        self.assertEqual(code, inst.EXIT_NOT_INSTALLED)

    def test_dry_run_of_lumen_dark_writes_nothing(self):
        code, out = lines(inst.install, self.kh, dry_run=True, options=self.dark)
        self.assertEqual(code, 0, out)
        self.assertIn(f"Lumen Dark, default theme {self.version}, 13 patches", out)
        self.assertIn(f"swap it in at {self.dark_theme}", out)
        self.assertIn(str(self.backups / "lumen-dark"), out)
        self.assertEqual(self.theme_dirs(), [self.layout])
        self.assertFalse(self.backups.exists())

    def cli(self, *args: str) -> tuple[int, str]:
        extra = []
        if args[0] in ("install", "sync"):
            extra = ["--owner", ""] + ([] if "all" in args else ["--screenshot", str(self.shot)])
        if args[0] in ("hold", "release"):
            argv = [*args, "--backup-root", str(self.backups)]
        else:
            argv = [*args, "--keyhelp", str(self.kh), "--assets", str(self.assets), "--backup-root", str(self.backups),
                    *extra]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(argv)
        return code, stdout.getvalue() + stderr.getvalue()

    def settings_of(self, folder: Path) -> dict:
        return json.loads((folder / "_settings.json").read_text(encoding="utf-8"))

    def test_cli_variant_all(self):
        code, out = self.cli("sync", "--variant", "all")
        self.assertEqual(code, 0, out)
        self.assertIn("Lumen Dark is not installed", out)
        self.assertFalse(self.backups.exists(), "nothing installed: no lock, no backup folder")
        self.assertEqual(self.cli("check-update", "--variant", "all")[0], inst.EXIT_NOT_INSTALLED)
        self.assertEqual(self.cli("install", "--variant", "lumen-dark")[0], 0)
        code, out = self.cli("check-update", "--variant", "all")
        self.assertEqual(code, 0, out)
        self.assertIn("== Lumen Dark (theme/lumen-dark)", out)
        fk.set_version(self.kh, self.newer(5))
        self.assertEqual(self.cli("check-update", "--variant", "all")[0], inst.EXIT_REBUILD_NEEDED)
        code, out = self.cli("sync", "--variant", "all")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((self.dark_theme / "_settings.json").read_text())["lumen_base_version"], self.newer(5))
        self.assertFalse(self.lumen.exists(), "sync never installs a variant that is not installed")
        self.assertEqual(self.cli("check-update", "--variant", "all")[0], 0)

    def test_cli_variant_all_reports_the_worst_result(self):
        self.assertEqual(self.cli("install")[0], 0)
        self.assertEqual(self.cli("install", "--variant", "lumen-dark")[0], 0)
        fk.set_version(self.kh, self.newer(5))
        with inst.run_lock(self.options):            # Lumen busy: Lumen Dark still syncs
            code, out = self.cli("sync", "--variant", "all")
        self.assertEqual(code, inst.EXIT_TEMPFAIL, out)
        self.assertEqual(json.loads((self.dark_theme / "_settings.json").read_text())["lumen_base_version"], self.newer(5))
        self.assertEqual(json.loads((self.lumen / "_settings.json").read_text())["lumen_base_version"], self.version)

    def test_cli_variant_all_retries_a_busy_theme_before_reporting_the_other_ones_failure(self):
        """A busy Lumen (75) and a Lumen Dark whose own patch no longer fits (1): sync --variant all
        exits 75, so the unit retries Lumen 10 minutes later; once nothing is busy, Lumen is rebuilt
        and the run exits 1 for Lumen Dark."""
        self.assertEqual(self.cli("install")[0], 0)
        self.assertEqual(self.cli("install", "--variant", "lumen-dark")[0], 0)
        fk.set_version(self.kh, self.newer(5))
        base = self.base / "templates" / "layout" / "base.twig"
        text = base.read_text(encoding="utf-8")
        self.assertIn('<meta name="theme-color" content="#ffffff">', text)
        base.write_text(text.replace('<meta name="theme-color" content="#ffffff">',
                                     '<meta name="theme-color" content="#fff">'), encoding="utf-8")
        with inst.run_lock(self.options):
            code, out = self.cli("sync", "--variant", "all")
        self.assertEqual(code, inst.EXIT_TEMPFAIL, out)
        self.assertIn("another lumen-panel run is active for Lumen", out)
        self.assertIn("[night-theme-color]: anchor not found", out)
        code, out = self.cli("sync", "--variant", "all")
        self.assertEqual(code, inst.EXIT_FAILED, out)
        self.assertEqual(self.settings_of(self.lumen)["lumen_base_version"], self.newer(5), "Lumen follows the panel")
        self.assertEqual(self.settings_of(self.dark_theme)["lumen_base_version"], self.version,
                         "Lumen Dark keeps its previous build")

    def test_cli_screenshot_needs_a_single_variant(self):
        code, out = self.cli("sync", "--variant", "all", "--screenshot", str(self.shot))
        self.assertEqual(code, inst.EXIT_USAGE, out)
        self.assertIn("--screenshot needs a single --variant", out)
        self.assertFalse(self.backups.exists())

    def test_cli_hold_and_release_every_variant(self):
        code, out = self.cli("hold", "--variant", "all")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.backups / "HOLD").is_file())
        self.assertTrue((self.backups / "lumen-dark" / "HOLD").is_file())
        self.assertIn("== Lumen Dark (theme/lumen-dark)", out)
        self.assertIn("release --variant lumen-dark", out)
        self.assertEqual(self.cli("install", "--variant", "lumen-dark")[0], 0)   # an install ends its hold
        self.assertFalse((self.backups / "lumen-dark" / "HOLD").exists())
        self.assertTrue((self.backups / "HOLD").is_file(), "Lumen is still held")
        code, out = self.cli("release", "--variant", "all")
        self.assertEqual(code, 0, out)
        self.assertFalse((self.backups / "HOLD").exists())
        self.assertIn("not held; nothing to do", out)
        with inst.run_lock(self.dark):                 # one variant busy: the other is still released
            self.assertEqual(self.cli("hold", "--variant", "all")[0], inst.EXIT_TEMPFAIL)
        self.assertTrue((self.backups / "HOLD").is_file())
        self.assertFalse((self.backups / "lumen-dark" / "HOLD").exists())

    def test_sync_moves_the_leftovers_of_a_theme_that_is_not_installed(self):
        """A first install stopped after the build wrote _settings.json leaves a folder the panel may
        list; the next sync of that theme moves it to its backups, and only that theme's folders."""
        self.assertEqual(self.cli("install")[0], 0)
        stale = self.kh / "theme" / ".lumen-dark-staging-20261021T030000000000Z"
        stale.mkdir()
        (stale / "_settings.json").write_text('{"name": "Lumen Dark"}', encoding="utf-8")
        code, out = self.cli("sync", "--variant", "all")
        self.assertEqual(code, 0, out)
        self.assertIn("Lumen Dark is not installed", out)
        self.assertEqual(self.theme_dirs(), [self.layout, "lumen"])
        moved = list((self.backups / "lumen-dark").glob("*/stale/.lumen-dark-staging-20261021T030000000000Z"))
        self.assertEqual(len(moved), 1, out)
        lumen_left = self.kh / "theme" / ".lumen-previous-20261021T040000000000Z"
        lumen_left.mkdir()
        stale.mkdir()
        code, out = lines(inst.sync, self.kh, options=self.dark)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.theme_dirs(), [".lumen-previous-20261021T040000000000Z", self.layout, "lumen"],
                         "Lumen's leftover waits for a run of Lumen")
        self.assertFalse(stale.exists())

    def test_a_build_and_backup_from_before_lumen_dark_still_verify_and_roll_back(self):
        """What Lumen looked like before variants existed (the live panel's first install): a build
        record without "variant", substitutions without LUMEN_THEME_DIR and patch texts with the
        literal /theme/lumen/. verify (with and without the panel), check-update and rollback --from
        must keep reading it."""
        with self.at("7Z"):
            self.assertEqual(lines(inst.install, self.kh, options=self.options)[0], 0)
        record = self.lumen / "_lumen_build.json"
        data = json.loads(record.read_text(encoding="utf-8"))
        data.pop("variant")
        data["substitutions"].pop("LUMEN_THEME_DIR")
        for item in data["patches"]:
            item["text"] = item["text"].replace("@@LUMEN_THEME_DIR@@", "lumen")
        record.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        for report in (verify(self.lumen), verify(self.lumen, self.kh), verify(self.lumen, self.kh, variant=LUMEN)):
            self.assertTrue(report.ok, report.errors)
        code, out = lines(inst.check_update, self.kh, options=self.options)
        self.assertEqual(code, 0, out)
        saved = self.backups / "20261021T000000000000Z"
        saved.mkdir(parents=True)
        shutil.copytree(self.lumen, saved / "lumen")
        with self.at("8Z"):
            code, out = lines(inst.rollback, self.kh, saved, options=self.options)
        self.assertEqual(code, 0, out)
        self.assertTrue((self.backups / "HOLD").is_file())
        self.assertFalse((self.backups / "lumen-dark").exists(), "Lumen Dark's folder is not touched")
        self.assertTrue(verify(self.lumen, self.kh).ok)

    def test_cli_verify_reads_the_variant_from_the_build_record(self):
        self.assertEqual(self.cli("install", "--variant", "lumen-dark")[0], 0)
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(cli.main(["verify", str(self.dark_theme), "--keyhelp", str(self.kh)]), 0)
            self.assertEqual(cli.main(["verify", str(self.dark_theme), "--variant", "lumen-dark"]), 0)
            self.assertEqual(cli.main(["verify", str(self.dark_theme), "--variant", "lumen"]), 1)
        self.assertIn("ok: pro boundary", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
