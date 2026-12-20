"""Check a built (or installed) Lumen theme folder before KeyHelp gets to see it.

The variant (Lumen or Lumen Dark) is read from the build record; a caller can name the variant
it expects, and a folder named after one variant (theme/lumen, theme/lumen-dark) must hold a
build of that variant.

Checks:
  1. _settings.json and _lumen_build.json exist and say what a build of the variant says;
  2. every default-theme template has a counterpart (against the live default theme when
     --keyhelp is given, otherwise against the build record), and there are no stale extras;
  2b. every template has the right content, byte for byte: with --keyhelp, an unpatched template
     equals the live default theme's file and a patched one equals the live file with the recorded
     patches applied again; without it, every file matches the sha256 in the build record. A
     truncated or half-copied template fails here;
  3. every patch of the build record is present exactly once (its marker comment);
  4. the patched templates pass the Twig sanity check (delimiters and block tags balanced);
  5. every theme/<variant>/... file a template refers to exists below the theme folder, and no
     template refers to the folder of another variant;
  6. _screenshot.png exists;
  2c. the build fits the install's layout (with --keyhelp): built from the same default theme
     folder (theme/default since KeyHelp 26.2, theme/bulma before), no template still uses
     {{ _app.theme.url }} (it would load the default theme's files from the variant's folder), and
     no template loads files from the other layout's folder;
  7. for a variant without a dark mode (Lumen Dark): no template can load one of the default
     theme's dark stylesheets, and no patch text uses the panel's dark-mode switch, its dark
     stylesheets or its 'dark/' images (the Pro boundary).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
import re
from pathlib import Path

from . import BASE_THEME_DIR_NAMES, LEGACY_BASE_THEME_DIR_NAME, variants
from .build import MANIFEST_NAME
from .keyhelp import KeyHelpError, KeyHelpTree, layout_text, list_files
from .patches import PatchError, marker, patch_contents, patch_from_record, read_text_exact, rebase
from .twig import asset_references, check as twig_check

SERVED_DIRS = frozenset({"css", "fonts", "img", "js", "vendor"})
KEYHELP_APACHE_CONF = Path("/etc/apache2/keyhelp/keyhelp.conf")


def keyhelp_served_dirs(conf: Path = KEYHELP_APACHE_CONF) -> frozenset[str]:
    """Folders below theme/<name>/assets/ the panel's Apache config serves (its AliasMatch), or the
    KeyHelp 26.3 set when the config can't be read (tests, other web servers)."""
    try:
        text = conf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return SERVED_DIRS
    m = re.search(r'AliasMatch\s+"\^/theme/[^"]*?/assets/\(([a-z0-9_|-]+)\)/', text)
    return frozenset(m.group(1).split("|")) if m else SERVED_DIRS
from .variants import PRO_DARK_MODE_MARKERS, Variant


@dataclass
class VerifyReport:
    errors: list[str] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _load_json(path: Path, report: VerifyReport) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        report.errors.append(f"{path.name}: missing")
        return None
    except (OSError, ValueError) as exc:
        report.errors.append(f"{path.name}: unreadable ({exc})")
        return None
    if not isinstance(data, dict):
        report.errors.append(f"{path.name}: not a JSON object")
        return None
    return data


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_contents(templates_dir: Path, files: list[str], manifest: dict, live: Path | None,
                    report: VerifyReport) -> None:
    before = len(report.errors)
    if live is None:
        recorded = manifest.get("template_sha256")
        if not isinstance(recorded, dict):
            report.errors.append("_lumen_build.json: no template_sha256 (built by an older lumen-panel); rebuild")
            return
        for rel in files:
            if recorded.get(rel) != _sha(templates_dir / rel):
                report.errors.append(f"templates/{rel}: content differs from the build record (truncated or "
                                     "changed?); rebuild")
        if len(report.errors) == before:
            report.passed.append(f"contents ({len(files)} files match the build record byte for byte)")
        return
    try:
        patches = [patch_from_record(item) for item in manifest.get("patches", [])]
    except PatchError as exc:
        report.errors.extend(exc.failures)
        return
    substitutions = manifest.get("substitutions")
    if not isinstance(substitutions, dict):
        report.errors.append("_lumen_build.json: no substitutions (built by an older lumen-panel); rebuild")
        return
    base_url = manifest.get("base_url")
    base_url = base_url if isinstance(base_url, str) else None
    patched = {p.file for p in patches}
    for rel in files:
        if rel in patched:
            continue
        want_bytes = (live / rel).read_bytes()
        if rel.endswith(".twig"):
            want_bytes = rebase(want_bytes.decode("utf-8", errors="surrogateescape"), base_url).encode(
                "utf-8", errors="surrogateescape")
        if (templates_dir / rel).read_bytes() != want_bytes:
            report.errors.append(f"templates/{rel}: content differs from the default theme (truncated, or the "
                                 "default theme changed since the build); rebuild")
    originals = {rel: read_text_exact(live / rel) if (live / rel).is_file() else None for rel in sorted(patched)}
    try:
        want = patch_contents(originals, patches, {str(k): str(v) for k, v in substitutions.items()})
    except PatchError as exc:
        report.errors.extend(f"live default theme: {f}" for f in exc.failures)
        return
    for rel, content in sorted(want.items()):
        path = templates_dir / rel
        if not path.is_file() or path.read_bytes() != rebase(content, base_url).encode("utf-8"):
            report.errors.append(f"templates/{rel}: is not the live default theme's file with the recorded patches "
                                 "applied; rebuild")
    if len(report.errors) == before:
        where = f" with theme URLs pointed at {base_url}" if base_url else ""
        report.passed.append(f"contents ({len(files) - len(want)} files equal the default theme{where}, {len(want)} "
                             "patched files reproduce exactly)")


def _variant_of(theme_dir: Path, manifest: dict | None, expected: Variant | None,
                report: VerifyReport) -> Variant | None:
    """The variant the folder holds (build record; builds before Lumen Dark are Lumen)."""
    name = (manifest or {}).get("variant", variants.DEFAULT_VARIANT.name)
    found = variants.VARIANTS.get(name) if isinstance(name, str) else None
    if found is None:
        report.errors.append(f"{MANIFEST_NAME}: unknown variant {name!r}")
        return None
    if expected is not None and found is not expected:
        report.errors.append(f"{MANIFEST_NAME}: a build of '{found.display_name}', expected '{expected.display_name}'")
        return None
    named = variants.by_dir_name(theme_dir.name)
    if named is not None and named is not found:
        report.errors.append(f"{theme_dir}: the folder of '{named.display_name}' holds a build of "
                             f"'{found.display_name}'")
        return None
    return found


def build_layout(manifest: dict) -> str:
    """The default theme folder a build was made from (builds before KeyHelp 26.2 support: bulma)."""
    name = manifest.get("base_theme", LEGACY_BASE_THEME_DIR_NAME)
    return name if isinstance(name, str) else LEGACY_BASE_THEME_DIR_NAME


def layout_mismatch(manifest: dict, tree: KeyHelpTree) -> str | None:
    """Why a build does not fit this KeyHelp's layout, or None when it does (tree validated)."""
    built = build_layout(manifest)
    if built == tree.layout:
        return None
    return (f"built for {layout_text(built)}, but this panel is {tree.describe()}; its templates would load "
            f"files from /theme/{built}/. Rebuild it here (install) instead of reusing this build")


def _check_layout(templates_dir: Path, files: list[str], manifest: dict, tree: KeyHelpTree | None,
                  report: VerifyReport) -> None:
    before = len(report.errors)
    if tree is not None:
        why = layout_mismatch(manifest, tree)
        if why:
            report.errors.append(f"{MANIFEST_NAME}: {why}")
    # with --keyhelp, the folder this panel has; otherwise the one the build was made for
    base = tree.layout if tree is not None else build_layout(manifest)
    for rel in files:
        if not rel.endswith(".twig"):
            continue
        src = (templates_dir / rel).read_text(encoding="utf-8", errors="replace")
        if "_app.theme.url" in src:
            report.errors.append(f"templates/{rel}: still uses _app.theme.url, which points at this theme's own "
                                 "folder instead of the default theme's; rebuild")
        for other in BASE_THEME_DIR_NAMES:
            if other != base and asset_references(src, other):
                report.errors.append(f"templates/{rel}: loads files from theme/{other}/, but the default theme "
                                     f"is theme/{base}/; rebuild")
    if len(report.errors) == before:
        report.passed.append(f"layout (theme/{base})")


def _check_pro_boundary(templates_dir: Path, files: list[str], manifest: dict, report: VerifyReport) -> None:
    """A variant without a dark mode never loads or switches the panel's own dark mode."""
    before = len(report.errors)
    base = build_layout(manifest)
    for rel in files:
        if not rel.endswith(".twig"):
            continue
        src = (templates_dir / rel).read_text(encoding="utf-8", errors="replace")
        for ref in asset_references(src, base):
            if ref.startswith("assets/css/") and "-dark" in ref:
                report.errors.append(f"templates/{rel}: can load the default theme's dark stylesheet "
                                     f"theme/{base}/{ref}; this variant has no dark mode")
    for item in manifest.get("patches", []):
        text = item.get("text", "") if isinstance(item, dict) else ""
        used = [m for m in PRO_DARK_MODE_MARKERS if m in text]
        if used:
            report.errors.append(f"patch {item.get('id')}: its text uses {', '.join(used)} (the panel's dark mode); "
                                 "this variant has no dark mode")
    if len(report.errors) == before:
        report.passed.append("pro boundary (no dark stylesheet, dark-mode switch or dark images of the panel)")


def verify(theme_dir: Path, keyhelp_root: Path | None = None, variant: Variant | None = None) -> VerifyReport:
    report = VerifyReport()
    settings = _load_json(theme_dir / "_settings.json", report)
    manifest = _load_json(theme_dir / MANIFEST_NAME, report)
    v = _variant_of(theme_dir, manifest, variant, report)
    if settings is not None and v is not None:
        wrong = [k for k, want in (("name", v.display_name), ("path_to_templates", "templates/"),
                                   ("has_dark_mode", v.has_dark_mode)) if settings.get(k) != want]
        if wrong or not settings.get("lumen_base_version"):
            report.errors.append(f"_settings.json: unexpected or missing {', '.join(wrong) or 'lumen_base_version'}")
        else:
            report.passed.append("settings")
    if manifest is None or v is None:
        return report

    templates_dir = theme_dir / "templates"
    try:
        have = set(list_files(templates_dir)) if templates_dir.is_dir() else set()
    except KeyHelpError as exc:
        report.errors.append(str(exc))
        return report

    # 2. counterparts
    tree: KeyHelpTree | None = None
    if keyhelp_root is not None:
        try:
            tree = KeyHelpTree(keyhelp_root).validate()
            expected = set(tree.base_template_files())
            against = "the default theme"
        except KeyHelpError as exc:
            report.errors.append(str(exc))
            return report
    else:
        expected = set(manifest.get("templates", []))
        against = "the build record"
    missing = sorted(expected - have)
    extra = sorted(have - expected)
    for rel in missing:
        report.errors.append(f"templates/{rel}: missing (present in {against}); rebuild")
    for rel in extra:
        report.errors.append(f"templates/{rel}: not in {against} (stale after a KeyHelp update?); rebuild")
    if expected and not missing and not extra:
        report.passed.append(f"templates ({len(expected)} files match {against})")

    # 2b. contents
    live = tree.base_templates if tree is not None else None
    _check_contents(templates_dir, sorted(have & expected), manifest, live, report)

    # 2c. layout
    _check_layout(templates_dir, sorted(have), manifest, tree, report)

    # 3. patches present exactly once
    patch_ok = True
    patched: set[str] = set()
    for p in manifest.get("patches", []):
        path = templates_dir / p["file"]
        patched.add(p["file"])
        try:
            count = path.read_text(encoding="utf-8").count(marker(p["id"]))
        except OSError:
            count = 0
        if count != 1:
            patch_ok = False
            report.errors.append(f"templates/{p['file']}: patch {p['id']} present {count} times (expected 1)")
    if patch_ok and manifest.get("patches"):
        report.passed.append(f"patches ({len(manifest['patches'])} applied once each)")

    # 4. Twig sanity of the patched files
    twig_ok = True
    for rel in sorted(patched):
        path = templates_dir / rel
        if not path.is_file():
            continue
        for problem in twig_check(path.read_text(encoding="utf-8")):
            twig_ok = False
            report.errors.append(f"templates/{rel}: Twig {problem}")
    if twig_ok and patched:
        report.passed.append(f"twig syntax ({len(patched)} patched files)")

    # 5. referenced theme/<variant>/ files exist; no reference to another variant's folder
    refs_ok = True
    nrefs = 0
    others = [o for o in variants.VARIANTS.values() if o is not v]
    for rel in sorted(have):
        if not rel.endswith(".twig"):
            continue
        src = (templates_dir / rel).read_text(encoding="utf-8", errors="replace")
        for ref in asset_references(src, v.dir_name):
            nrefs += 1
            if ref.startswith("<dynamic>"):
                refs_ok = False
                report.errors.append(f"templates/{rel}: cannot resolve theme/{v.dir_name}/{ref[9:]}")
            elif not (theme_dir / ref).is_file():
                refs_ok = False
                report.errors.append(f"templates/{rel}: theme/{v.dir_name}/{ref} does not exist")
        for other in others:
            for ref in asset_references(src, other.dir_name):
                refs_ok = False
                report.errors.append(f"templates/{rel}: refers to theme/{other.dir_name}/{ref.removeprefix('<dynamic>')}, "
                                     f"the folder of '{other.display_name}'")
    if refs_ok:
        report.passed.append(f"assets ({nrefs} references resolved)")

    # 5b. every asset sits where KeyHelp's web server serves theme files (assets/css|fonts|img|js|vendor
    # since 26.3); anything else answers 404 and the theme silently loses its styles and logos
    served_dirs = keyhelp_served_dirs()
    assets_root = theme_dir / "assets"
    unserved = sorted(str(f.relative_to(assets_root)) for f in assets_root.rglob("*")
                      if f.is_file() and f.relative_to(assets_root).parts[0] not in served_dirs) if assets_root.is_dir() else []
    if unserved:
        report.errors.append(f"assets the panel does not serve (only {', '.join(sorted(served_dirs))}/ are): {', '.join(unserved[:8])}")
    else:
        report.passed.append(f"served folders ({', '.join(sorted(served_dirs))})")

    # 6. screenshot
    if (theme_dir / "_screenshot.png").is_file():
        report.passed.append("screenshot")
    else:
        report.errors.append("_screenshot.png: missing")

    # 7. the Pro boundary of a variant without a dark mode
    if not v.has_dark_mode:
        _check_pro_boundary(templates_dir, sorted(have), manifest, report)
    return report
