#!/usr/bin/env python3
"""Check agent guidance: skill metadata and inventory, and every local Markdown link,
anchor, and AGENTS.md path reference in the repository."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
LINK = re.compile(r"\[[^\]\n]+\]\(([^)\n]+)\)")
FENCE = re.compile(r"(?ms)^\x60\x60\x60[^\n]*\n.*?^\x60\x60\x60\s*$")
CODE_PATH = re.compile(
    r"\x60([\w.@-]+(?:/[\w.@-]*)+|[\w-]+\.(?:py|md|json|toml|ya?ml|tsx?|mjs|cjs))\x60"
)


def scalar(value: str) -> str | bool:
    """Read the simple scalar form used by this project's skill metadata."""
    value = value.strip()
    if value.startswith('"'):
        return json.loads(value)
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if value in ("true", "false"):
        return value == "true"
    return value


def frontmatter(path: Path) -> dict[str, str | bool]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise ValueError("missing YAML frontmatter")
    header = text[4:].split("\n---\n", 1)[0]
    fields: dict[str, str | bool] = {}
    for line in header.splitlines():
        if not line or line.startswith((" ", "\t", "#")):
            continue
        key, separator, value = line.partition(":")
        if not separator or key in fields:
            raise ValueError(f"invalid or duplicate field: {key}")
        fields[key] = scalar(value)
    for key in ("name", "description"):
        value = fields.get(key)
        if not isinstance(value, str) or not value.strip() or value in ("|", ">"):
            raise ValueError(f"{key} must be a nonempty single-line scalar")
    return fields


def anchors(path: Path) -> set[str]:
    """GitHub heading slugs and explicit HTML anchors of a Markdown file."""
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    found = set(re.findall(r'<a (?:id|name)="([^"]+)"', text))
    counts: dict[str, int] = {}
    for heading in re.findall(r"^#{1,6}[ \t]+(.+?)[ \t#]*$", text, re.M):
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
        count = counts.get(slug, 0)
        counts[slug] = count + 1
        found.add(slug if count == 0 else f"{slug}-{count}")
    return found


def local_links(path: Path, repo: Path) -> list[str]:
    errors = []
    # Examples in code fences are not navigable document references.
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    for match in LINK.finditer(text):
        target = match.group(1).strip().strip("<>").split(" ", 1)[0]
        parsed = urlsplit(target)
        if parsed.scheme in ("http", "https", "mailto", "codex") or parsed.netloc:
            continue
        if parsed.scheme:
            errors.append(
                f"{path.relative_to(repo)}: unsupported local reference: {target}"
            )
            continue
        resolved = (
            (path.parent / unquote(parsed.path)).resolve() if parsed.path else path
        )
        if not resolved.is_relative_to(repo):
            errors.append(
                f"{path.relative_to(repo)}: reference escapes project: {target}"
            )
        elif not resolved.exists():
            errors.append(f"{path.relative_to(repo)}: missing reference: {target}")
        elif (
            parsed.fragment
            and resolved.suffix == ".md"
            and unquote(parsed.fragment).lower() not in anchors(resolved)
        ):
            errors.append(f"{path.relative_to(repo)}: missing anchor: {target}")
    return errors


def named_paths(path: Path, repo: Path) -> list[str]:
    """Code-formatted repository paths in an AGENTS.md file must exist."""
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    bases = (path.parent, repo)
    return [
        f"{path.relative_to(repo)}: missing path: {name}"
        for name in dict.fromkeys(CODE_PATH.findall(text))
        # Git refs such as origin/main are not paths: require a known first part.
        if any((base / name.split("/")[0]).exists() for base in bases)
        and not any((base / name).exists() for base in bases)
    ]


def markdown_files(repo: Path) -> list[Path]:
    listed = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z", "--", "*.md"],
        check=False,
        capture_output=True,
    )
    if listed.returncode == 0:
        names = listed.stdout.decode("utf-8").split("\0")
        return [repo / name for name in names if name]
    return [
        path
        for path in repo.rglob("*.md")
        if not {"node_modules", ".git"} & set(path.relative_to(repo).parts)
    ]


def guidance_errors(repo: Path) -> list[str]:
    errors = []
    skills = repo / ".agents" / "skills"
    for path in markdown_files(repo):
        if path.is_relative_to(skills) or not path.is_file():
            continue
        errors.extend(local_links(path, repo))
        if path.name == "AGENTS.md":
            errors.extend(named_paths(path, repo))
    return errors


def file_hashes(folder: Path, *, skip: str = "") -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in folder.rglob("*")
        if path.is_file() and path.relative_to(folder).as_posix() != skip
    }


def emil_inventory(base: Path, errors: list[str]) -> set[str]:
    lock = base / "emil-lock.json"
    if not lock.exists():
        return set()
    manifest = json.loads(lock.read_text(encoding="utf-8"))
    if (
        manifest["schema_version"] != 1
        or manifest["repository"] != "https://github.com/emilkowalski/skills"
        or not re.fullmatch(r"[0-9a-f]{40}", manifest["commit"])
    ):
        raise ValueError("invalid Emil skills source pin")
    license_path = base / "licenses" / "emilkowalski-skills-MIT.txt"
    if (
        hashlib.sha256(license_path.read_bytes()).hexdigest()
        != manifest["license_sha256"]
    ):
        raise ValueError("Emil skills license is missing or modified")
    skills = manifest["skills"]
    if not isinstance(skills, dict) or not skills:
        raise ValueError("invalid Emil skills inventory")
    for name, sources in skills.items():
        if (
            not NAME.fullmatch(name)
            or not isinstance(sources, dict)
            or "SKILL.md" not in sources
            or any(not DIGEST.fullmatch(digest) for digest in sources.values())
        ):
            raise ValueError(f"invalid Emil skill source record: {name}")
        folder = base / name
        # Codex invocation metadata can sit beside the unmodified upstream files.
        if file_hashes(folder, skip="agents/openai.yaml") != sources:
            errors.append(f"vendored Emil skill files differ from source pin: {name}")
    return set(skills)


def check(repo: Path, upstream: Path | None = None) -> list[str]:
    repo = repo.resolve()
    base = repo / ".agents" / "skills"
    if base.is_symlink() or not base.resolve().is_relative_to(repo):
        return ["skill directory escapes the project"]
    errors: list[str] = []
    try:
        manifest = json.loads((base / "upstream-lock.json").read_text(encoding="utf-8"))
        if manifest["schema_version"] != 1:
            raise ValueError("unsupported manifest schema")
        if manifest["repository"] != "https://github.com/mattpocock/skills":
            raise ValueError("unexpected upstream repository")
        if not re.fullmatch(r"[0-9a-f]{40}", manifest["commit"]):
            raise ValueError("upstream commit must be an immutable SHA")
        entries = manifest["skills"]
        projects = manifest["project_skills"]
        if (
            not isinstance(entries, list)
            or not entries
            or not isinstance(projects, list)
        ):
            raise ValueError("invalid skill inventory")
        expected = set(projects)
        if len(expected) != len(projects):
            raise ValueError("duplicate project skill")
        source_names: set[str] = set()
        for entry in entries:
            name = entry["name"]
            if entry["bucket"] not in (
                "engineering",
                "productivity",
                "misc",
                "in-progress",
            ):
                raise ValueError(f"invalid upstream bucket: {name}")
            if not NAME.fullmatch(name) or name in source_names:
                raise ValueError(f"invalid or duplicate upstream skill: {name}")
            source_names.add(name)
            if entry["source_path"] != f"skills/{entry['bucket']}/{name}":
                raise ValueError(f"invalid upstream path: {name}")
            if entry["decision"] not in ("adapted", "excluded") or not entry["reason"]:
                raise ValueError(f"missing audit decision: {name}")
            files = entry["source_files"]
            if "SKILL.md" not in files or any(
                not DIGEST.fullmatch(v) for v in files.values()
            ):
                raise ValueError(f"invalid source digests: {name}")
            if entry["decision"] == "adapted":
                local_name = entry["local_skill"]
                if not isinstance(local_name, str) or local_name in expected:
                    raise ValueError(f"invalid or duplicate local mapping: {name}")
                expected.add(local_name)
            elif entry["local_skill"] is not None:
                raise ValueError(f"excluded skill has a local mapping: {name}")
        if any(not NAME.fullmatch(name) for name in expected):
            raise ValueError("invalid project skill name")
        license_path = (base / manifest["license_file"]).resolve()
        if not license_path.is_relative_to(base.resolve()):
            raise ValueError("license path escapes project skills")
        if (
            hashlib.sha256(license_path.read_bytes()).hexdigest()
            != manifest["license_sha256"]
        ):
            raise ValueError("upstream license is missing or modified")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"skill inventory: {exc}"]

    for path in base.rglob("*"):
        if path.is_symlink():
            errors.append(
                f"{path.relative_to(repo)}: keep project skills as regular files"
            )

    try:
        emil_skills = emil_inventory(base, errors)
        if expected & emil_skills:
            raise ValueError(
                f"duplicate Emil skill mappings: {sorted(expected & emil_skills)}"
            )
        expected.update(emil_skills)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [*errors, f"Emil skill inventory: {exc}"]

    found: set[str] = set()
    for path in sorted(base.rglob("SKILL.md")):
        try:
            fields = frontmatter(path)
            name = str(fields["name"])
            if not NAME.fullmatch(name) or len(name) >= 64 or name != path.parent.name:
                raise ValueError("skill name must match its directory and naming rules")
            if len(str(fields["description"])) > 1024:
                raise ValueError("skill description exceeds 1024 characters")
            if name in found or path != base / name / "SKILL.md":
                raise ValueError("duplicate or nested skill entrypoint")
            found.add(name)
            metadata = path.parent / "agents" / "openai.yaml"
            ui = (
                ""
                if name in emil_skills and not metadata.exists()
                else metadata.read_text(encoding="utf-8")
            )
            policies = re.findall(
                r"^  allow_implicit_invocation: (true|false)\s*$", ui, re.M
            )
            if "allow_implicit_invocation" in ui and len(policies) != 1:
                raise ValueError("invalid invocation policy")
            if fields.get("disable-model-invocation") is True and policies != ["false"]:
                raise ValueError("explicit-only skill conflicts with invocation policy")
            for document in path.parent.rglob("*.md"):
                errors.extend(local_links(document, repo))
        except (OSError, ValueError, TypeError) as exc:
            errors.append(f"{path.relative_to(repo)}: {exc}")

    if found != expected:
        errors.append(
            f"skill inventory mismatch: missing={sorted(expected - found)}, unexpected={sorted(found - expected)}"
        )

    if upstream is not None:
        upstream = upstream.resolve()
        result = subprocess.run(
            ["git", "-C", str(upstream), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode or result.stdout.strip() != manifest["commit"]:
            errors.append("upstream checkout does not match the pinned commit")
        actual = {
            p.parent.relative_to(upstream).as_posix()
            for p in (upstream / "skills").rglob("SKILL.md")
        }
        recorded = {entry["source_path"] for entry in entries}
        if actual != recorded:
            errors.append("upstream audit does not cover every SKILL.md")
        for entry in entries:
            folder = upstream / entry["source_path"]
            if file_hashes(folder) != entry["source_files"]:
                errors.append(f"upstream source digest mismatch: {entry['name']}")
    return errors + guidance_errors(repo)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument(
        "--upstream",
        type=Path,
        help="Optional checkout for full source/commit verification",
    )
    args = parser.parse_args()
    errors = check(args.repo, args.upstream)
    if errors:
        for error in errors:
            print(error)
        return 1
    print("Agent guidance: skills, links, anchors, and AGENTS.md paths passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
