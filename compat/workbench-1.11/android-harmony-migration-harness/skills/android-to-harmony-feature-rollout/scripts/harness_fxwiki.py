"""fxwiki discovery, catalog identity, bridge files, and wiki-first helpers."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

BRIDGE_VERSION = 1
BRIDGE_FILENAME = "fxwiki-bridge.json"
CATALOG_REL = Path("android_wiki/wiki/indexes/manifest/catalog.json")
SYMBOLS_REL = Path("android_wiki/wiki/indexes/manifest/symbols.jsonl")
WIKI_INDEX_REL = Path("android_wiki/index.md")
CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
WIKI_PUBLISH_DELIVERY_ONLY = "delivery_ready_only"
WIKI_PUBLISH_TWO_PHASE = "scope_draft_and_delivery"
MCP_POLICY_WIKI_FIRST = "wiki_first_then_codegraph_then_targeted_local"
MCP_POLICY_LEGACY = "local_first_then_targeted_remote"
RETRIEVAL_POLICIES = frozenset({MCP_POLICY_WIKI_FIRST, MCP_POLICY_LEGACY})
LOCAL_ATTEMPT_TOOLS = frozenset({"rg", "git", "source_read", "wiki_read"})
CODEGRAPH_STATUS_TOOL = "kb_codegraph_status"
BINDING_MISSING = "missing"
BINDING_BOUND = "bound"
BINDING_NEW = "new_capability"
BINDING_CATALOG_MISSING = "catalog_missing"
PACKAGE_PATH_FIELDS = ("canonical_entry", "canonical_readme", "route_owner_readme")


def discover_wiki_root(harmony_root: Path, configured: str | Path | None = None) -> Path | None:
    """Resolve fxwiki root: explicit configured path, then harmony-root/fxwiki."""
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))
    candidates.append(Path(harmony_root) / "fxwiki")
    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = candidate.expanduser()
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            if (resolved / WIKI_INDEX_REL).is_file():
                return resolved.resolve(strict=False)
        except OSError:
            continue
    return None


def normalize_lookup_key(value: str) -> str:
    """Collapse punctuation/case so 虚拟装扮, 虚拟 装扮, 虚拟-装扮 share one key."""
    text = unicodedata.normalize("NFKC", (value or "").strip())
    text = text.replace("\\", "/")
    text = text.casefold()
    text = re.sub(r"[\s_\-·•./]+", "", text)
    text = re.sub(r"[\(\)\[\]（）【】:：,，]+", "", text)
    return text


def package_dir(relpath: str) -> str:
    path = relpath.replace("\\", "/").strip("/")
    if path.lower().endswith(".md"):
        path = path.rsplit("/", 1)[0]
    if path.endswith("/code_map"):
        path = path[: -len("/code_map")]
    return path.strip("/")


def package_leaf(relpath: str) -> str:
    directory = package_dir(relpath)
    return directory.rsplit("/", 1)[-1] if directory else ""


def canonical_package_relpath(row: dict[str, Any]) -> str:
    for field in ("canonical_readme", "route_owner_readme", "canonical_entry"):
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return package_dir(value) + "/"
    return ""


def _add_index_key(
    index: dict[str, list[tuple[str, str]]],
    key: str,
    feature_id: str,
    kind: str,
) -> None:
    if not key or not feature_id:
        return
    index.setdefault(key, []).append((feature_id, kind))


def build_catalog_index(catalog: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    """Map normalized identity keys to (feature_id, match_kind) hits."""
    index: dict[str, list[tuple[str, str]]] = {}
    features = catalog.get("features", [])
    if not isinstance(features, list):
        return index
    for row in features:
        if not isinstance(row, dict):
            continue
        feature_id = str(row.get("feature_id") or "").strip()
        if not feature_id:
            continue
        _add_index_key(index, normalize_lookup_key(feature_id), feature_id, "feature_id")
        for alias in row.get("aliases") or []:
            if isinstance(alias, str) and alias.strip():
                _add_index_key(index, normalize_lookup_key(alias), feature_id, "alias")
        title = row.get("title")
        if isinstance(title, str) and title.strip():
            _add_index_key(index, normalize_lookup_key(title), feature_id, "title")
        crumbs = row.get("breadcrumb") or []
        if isinstance(crumbs, list):
            parts = [str(item).strip() for item in crumbs if str(item).strip()]
            if parts:
                _add_index_key(index, normalize_lookup_key("/".join(parts)), feature_id, "breadcrumb")
        for field in PACKAGE_PATH_FIELDS:
            value = row.get(field)
            if isinstance(value, str) and value.strip():
                _add_index_key(index, normalize_lookup_key(package_dir(value)), feature_id, "package_dir")
                _add_index_key(index, package_dir(value).casefold(), feature_id, "package_dir")
    return index


def _unique_feature(hits: list[tuple[str, str]], raw: str) -> tuple[str, str] | None:
    if not hits:
        return None
    feature_ids = {feature_id for feature_id, _ in hits}
    if len(feature_ids) > 1:
        names = ", ".join(sorted(feature_ids))
        raise ValueError(
            f"fxwiki catalog identity {raw!r} is ambiguous across capabilities {names}; "
            "do not create a new package — pick the canonical feature_id and package_relpath"
        )
    kinds = {kind for _, kind in hits}
    kind = next(
        (item for item in ("feature_id", "package_dir", "alias", "title", "breadcrumb") if item in kinds),
        "alias",
    )
    return next(iter(feature_ids)), kind


def lookup_catalog_identity(
    index: dict[str, list[tuple[str, str]]],
    value: str,
    *,
    allow_weak_leaf: bool = False,
) -> tuple[str, str] | None:
    text = (value or "").strip()
    if not text:
        return None
    keys = [normalize_lookup_key(text)]
    directory = package_dir(text)
    if directory:
        keys.append(normalize_lookup_key(directory))
        keys.append(directory.casefold())
    if allow_weak_leaf:
        leaf = package_leaf(text)
        if leaf:
            keys.append(normalize_lookup_key(leaf))
    seen: set[str] = set()
    collected: list[tuple[str, str]] = []
    for key in keys:
        if not key or key in seen:
            continue
        seen.add(key)
        collected.extend(index.get(key, []))
    return _unique_feature(collected, text)


def catalog_features_by_id(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    features = catalog.get("features", [])
    if not isinstance(features, list):
        return result
    for row in features:
        if isinstance(row, dict) and row.get("feature_id"):
            result[str(row["feature_id"])] = row
    return result


def resolve_catalog_binding(
    catalog: dict[str, Any],
    capability: str,
    package_relpath: str,
) -> dict[str, Any]:
    """Reuse an existing catalog feature whenever id/alias/title/path match.

    Never invent a second package for the same identity. Capability vs package
    pointing at two different features is a hard conflict.
    """
    requested_capability = capability.strip()
    requested_package = package_relpath.replace("\\", "/").strip()
    if requested_package and not requested_package.endswith("/"):
        requested_package += "/"
    index = build_catalog_index(catalog)
    by_id = catalog_features_by_id(catalog)
    cap_hit = lookup_catalog_identity(index, requested_capability)
    path_hit = lookup_catalog_identity(index, requested_package, allow_weak_leaf=True)
    if cap_hit and path_hit and cap_hit[0] != path_hit[0]:
        raise ValueError(
            f"fxwiki capability {requested_capability!r} maps to {cap_hit[0]!r} "
            f"({cap_hit[1]}), but package {requested_package!r} maps to {path_hit[0]!r} "
            f"({path_hit[1]}); refuse to create a third or conflicting package"
        )
    hit = cap_hit or path_hit
    if not hit:
        return {
            "status": BINDING_NEW,
            "capability": requested_capability,
            "package_relpath": requested_package,
            "match_by": None,
            "requested_capability": requested_capability,
            "requested_package_relpath": requested_package,
            "remapped": False,
            "feature": None,
        }
    feature_id, match_by = hit
    row = by_id.get(feature_id) or {}
    canonical_package = canonical_package_relpath(row) or requested_package
    remapped = feature_id != requested_capability or package_dir(canonical_package) != package_dir(requested_package)
    return {
        "status": BINDING_BOUND,
        "capability": feature_id,
        "package_relpath": canonical_package,
        "match_by": match_by,
        "requested_capability": requested_capability,
        "requested_package_relpath": requested_package,
        "remapped": remapped,
        "feature": row,
    }


def default_code_map_paths(package_relpath: str) -> dict[str, str]:
    base = package_relpath.rstrip("/")
    return {
        "readme": f"{base}/README.md",
        "implementation": f"{base}/implementation.md",
        "code_map_android": f"{base}/code_map/live_android.md",
        "code_map_harmony": f"{base}/code_map/live_harmony.md",
    }


def vault_path(wiki_root: Path, relpath: str) -> Path:
    return Path(wiki_root) / "android_wiki" / relpath.replace("\\", "/").lstrip("/")


def package_file_presence(wiki_root: Path, package_relpath: str) -> dict[str, bool]:
    return {
        name: vault_path(wiki_root, rel).is_file()
        for name, rel in default_code_map_paths(package_relpath).items()
    }


def greenfield_missing_files(wiki_root: Path, package_relpath: str) -> list[str]:
    return [name for name, exists in package_file_presence(wiki_root, package_relpath).items() if not exists]


def bridge_template(
    *,
    capability: str,
    feature_id: str,
    wiki_root: str,
    package_relpath: str,
    run_id: str,
    harness_run_dir: str,
    android_head: str,
    harmony_head: str,
    wiki_publish_policy: str = WIKI_PUBLISH_TWO_PHASE,
    feature_id_maps_to_capability: bool | None = None,
    catalog_match: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if feature_id_maps_to_capability is None:
        feature_id_maps_to_capability = feature_id == capability
    payload: dict[str, Any] = {
        "version": BRIDGE_VERSION,
        "capability": capability,
        "feature_id": feature_id,
        "feature_id_maps_to_capability": feature_id_maps_to_capability,
        "wiki_root": wiki_root,
        "package_relpath": package_relpath.rstrip("/") + "/",
        "wiki_paths": default_code_map_paths(package_relpath),
        "wiki_publish_policy": wiki_publish_policy,
        "harness": {
            "run_id": run_id,
            "harness_run_dir": harness_run_dir,
            "last_verified_phase": "initialized",
        },
        "snapshots": {"android_head": android_head, "harmony_head": harmony_head},
    }
    if catalog_match:
        payload["catalog_match"] = catalog_match
    return payload


def validate_capability(capability: str) -> None:
    if not CAPABILITY_RE.fullmatch(capability.strip()):
        raise ValueError(
            "fxwiki capability must be stable snake_case (^[a-z][a-z0-9_]*$); "
            "use package_relpath / catalog aliases to reuse an existing feature"
        )


def validate_package_relpath(relpath: str) -> None:
    normalized = relpath.replace("\\", "/").strip("/")
    if not normalized.startswith("wiki/features/"):
        raise ValueError("fxwiki package_relpath must start with wiki/features/")


def load_catalog(wiki_root: Path) -> dict[str, Any] | None:
    path = wiki_root / CATALOG_REL
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def capability_in_catalog(catalog: dict[str, Any], capability: str) -> bool:
    try:
        resolved = resolve_catalog_binding(catalog, capability, "")
    except ValueError:
        return True
    return resolved["status"] == BINDING_BOUND


def fxwiki_binding_for_manifest(
    wiki_root: Path | None,
    capability: str | None,
    package_relpath: str | None,
    bridge_relative: str,
    wiki_publish_policy: str,
    resolution: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not capability or not package_relpath:
        return {
            "binding_status": BINDING_MISSING,
            "bridge_relative": bridge_relative,
            "wiki_publish_policy": wiki_publish_policy,
        }
    catalog = load_catalog(wiki_root) if wiki_root else None
    match: dict[str, Any] = {}
    status = BINDING_NEW
    bound_capability = capability
    bound_package = package_relpath
    if resolution:
        status = resolution["status"]
        bound_capability = resolution["capability"]
        bound_package = resolution["package_relpath"]
        match = {
            "match_by": resolution.get("match_by"),
            "requested_capability": resolution.get("requested_capability"),
            "requested_package_relpath": resolution.get("requested_package_relpath"),
            "remapped": bool(resolution.get("remapped")),
        }
    elif wiki_root and catalog is None:
        status = BINDING_CATALOG_MISSING
    elif catalog:
        resolved = resolve_catalog_binding(catalog, capability, package_relpath)
        status = resolved["status"]
        bound_capability = resolved["capability"]
        bound_package = resolved["package_relpath"]
        match = {
            "match_by": resolved.get("match_by"),
            "requested_capability": resolved.get("requested_capability"),
            "requested_package_relpath": resolved.get("requested_package_relpath"),
            "remapped": bool(resolved.get("remapped")),
        }
    elif wiki_root is None:
        status = BINDING_CATALOG_MISSING
    payload = {
        "binding_status": status,
        "wiki_root": str(wiki_root) if wiki_root else None,
        "capability": bound_capability,
        "package_relpath": bound_package.rstrip("/") + "/",
        "catalog_relative": str(CATALOG_REL).replace("\\", "/"),
        "bridge_relative": bridge_relative,
        "wiki_publish_policy": wiki_publish_policy,
    }
    if match:
        payload["catalog_match"] = match
    return payload


def wiki_read_ids(local_attempts: Any) -> set[str]:
    if not isinstance(local_attempts, list):
        return set()
    return {
        str(item.get("id"))
        for item in local_attempts
        if isinstance(item, dict) and item.get("tool") == "wiki_read" and str(item.get("id") or "").strip()
    }


def first_codegraph_query(queries: Any) -> dict[str, Any] | None:
    if not isinstance(queries, list):
        return None
    for query in queries:
        if not isinstance(query, dict):
            continue
        tool = str(query.get("tool") or "")
        if tool.startswith("kb_codegraph_") and tool != CODEGRAPH_STATUS_TOOL:
            return query
    return None


def wiki_read_precedes_codegraph(local_attempts: Any, queries: Any) -> bool:
    """True when a wiki_read exists and the first CodeGraph query links it."""
    ids = wiki_read_ids(local_attempts)
    if not ids:
        return False
    first = first_codegraph_query(queries)
    if first is None:
        return True
    linked = first.get("local_attempt_ids", [])
    if not isinstance(linked, list):
        return False
    return bool(ids.intersection(str(item) for item in linked))


def write_bridge(artifact_root: Path, bridge: dict[str, Any]) -> Path:
    path = artifact_root / BRIDGE_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bridge, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
