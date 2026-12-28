"""Plan, apply, and roll back private per-draft authoring scope registries.

The tool derives the reviewed draft set from the Zoolanding hub registry, reads
environment-scoped AWS_ROLE_ARN values from each resolved GitHub repository,
verifies each IAM role and its exact GitHub OIDC trust, and writes only private
S3 objects. It never reads secret values and never accepts legacy roleName
authorization.
"""

from __future__ import annotations

import argparse
import base64
from contextlib import suppress
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
from typing import Any, Optional
from urllib import error as urllib_error
from urllib import request as urllib_request
import zipfile
from zoneinfo import ZoneInfo


LEGACY_AUTHZ_KEY = "system/deploy-authz.json"
AUTHZ_KEY = "system/deploy-authz-v2.json"
SCOPE_KEY = "system/server-scopes.json"
ENVIRONMENTS = ("test", "production")
ENVIRONMENT_BUCKETS = {
    "test": "zoolanding-config-payloads-test",
    "production": "zoolanding-config-payloads",
}
LYNX_OFFER_OWNER = "LynxPardelle"
LYNX_OFFER_REPOS = {
    "curso-diseno-sonoro.music.lynxpardelle.com": "draft-curso-diseno-sonoro-music-lynxpardelle-com",
    "curso-music-business.music.lynxpardelle.com": "draft-curso-music-business-music-lynxpardelle-com",
    "curso-musica-electronica.music.lynxpardelle.com": "draft-curso-musica-electronica-music-lynxpardelle-com",
    "curso-produccion-audiovisual.music.lynxpardelle.com": "draft-curso-produccion-audiovisual-music-lynxpardelle-com",
    "masterclass-acordes.music.lynxpardelle.com": "draft-masterclass-acordes-music-lynxpardelle-com",
    "masterclass-artista-independiente.music.lynxpardelle.com": "draft-masterclass-artista-independiente-music-lynxpardelle-com",
    "masterclass-drum-rack.music.lynxpardelle.com": "draft-masterclass-drum-rack-music-lynxpardelle-com",
    "masterclass-edicion-del-sonido.music.lynxpardelle.com": "draft-masterclass-edicion-del-sonido-music-lynxpardelle-com",
    "masterclass-escalas-mayores.music.lynxpardelle.com": "draft-masterclass-escalas-mayores-music-lynxpardelle-com",
    "masterclass-escalas-menores.music.lynxpardelle.com": "draft-masterclass-escalas-menores-music-lynxpardelle-com",
    "masterclass-estructura-musical.music.lynxpardelle.com": "draft-masterclass-estructura-musical-music-lynxpardelle-com",
    "masterclass-grabacion-de-voz-e-instrumentos.music.lynxpardelle.com": "draft-masterclass-grabacion-de-voz-e-instrumentos-lp-offer",
    "masterclass-impulse.music.lynxpardelle.com": "draft-masterclass-impulse-music-lynxpardelle-com",
    "masterclass-industria-musical.music.lynxpardelle.com": "draft-masterclass-industria-musical-music-lynxpardelle-com",
    "masterclass-instrumentos-y-efectos-midi.music.lynxpardelle.com": "draft-masterclass-instrumentos-y-efectos-midi-lp-offer",
    "masterclass-intervalos.music.lynxpardelle.com": "draft-masterclass-intervalos-music-lynxpardelle-com",
    "masterclass-loops-en-vivo.music.lynxpardelle.com": "draft-masterclass-loops-en-vivo-music-lynxpardelle-com",
    "masterclass-masterizacion-profesional.music.lynxpardelle.com": "draft-masterclass-masterizacion-profesional-lp-offer",
    "masterclass-mezcla-digital.music.lynxpardelle.com": "draft-masterclass-mezcla-digital-music-lynxpardelle-com",
    "masterclass-notas-musicales.music.lynxpardelle.com": "draft-masterclass-notas-musicales-music-lynxpardelle-com",
    "masterclass-procesos-de-audio-1.music.lynxpardelle.com": "draft-masterclass-procesos-de-audio-1-music-lynxpardelle-com",
    "masterclass-procesos-de-audio-2.music.lynxpardelle.com": "draft-masterclass-procesos-de-audio-2-music-lynxpardelle-com",
    "masterclass-profesionaliza-tu-proyecto-musical.music.lynxpardelle.com": "draft-masterclass-profesionaliza-tu-proyecto-musical-lp-offer",
    "masterclass-redes-sociales-para-musicos.music.lynxpardelle.com": "draft-masterclass-redes-sociales-para-musicos-lp-offer",
    "masterclass-ritmo.music.lynxpardelle.com": "draft-masterclass-ritmo-music-lynxpardelle-com",
    "masterclass-ruteo-y-grupos.music.lynxpardelle.com": "draft-masterclass-ruteo-y-grupos-music-lynxpardelle-com",
    "masterclass-sampler.music.lynxpardelle.com": "draft-masterclass-sampler-music-lynxpardelle-com",
    "masterclass-simpler.music.lynxpardelle.com": "draft-masterclass-simpler-music-lynxpardelle-com",
    "masterclass-sintesis-aditiva-sustractiva-y-fm.music.lynxpardelle.com": "draft-masterclass-sintesis-aditiva-sustractiva-y-fm-lp-offer",
    "masterclass-sintesis-de-tabla-de-ondas.music.lynxpardelle.com": "draft-masterclass-sintesis-de-tabla-de-ondas-lp-offer",
    "masterclass-sintesis-organica-y-granular.music.lynxpardelle.com": "draft-masterclass-sintesis-organica-y-granular-lp-offer",
    "masterclass-sintesis-por-modelado-fisico.music.lynxpardelle.com": "draft-masterclass-sintesis-por-modelado-fisico-lp-offer",
    "servicio-animaciones.music.lynxpardelle.com": "draft-servicio-animaciones-music-lynxpardelle-com",
    "servicio-asesorias.music.lynxpardelle.com": "draft-servicio-asesorias-music-lynxpardelle-com",
    "servicio-clases-personalizadas.music.lynxpardelle.com": "draft-servicio-clases-personalizadas-music-lynxpardelle-com",
    "servicio-flyers-digitales.music.lynxpardelle.com": "draft-servicio-flyers-digitales-music-lynxpardelle-com",
    "servicio-jingles.music.lynxpardelle.com": "draft-servicio-jingles-music-lynxpardelle-com",
    "servicio-landing-pages.music.lynxpardelle.com": "draft-servicio-landing-pages-music-lynxpardelle-com",
    "servicio-logos.music.lynxpardelle.com": "draft-servicio-logos-music-lynxpardelle-com",
    "servicio-masterizacion.music.lynxpardelle.com": "draft-servicio-masterizacion-music-lynxpardelle-com",
    "servicio-mezcla.music.lynxpardelle.com": "draft-servicio-mezcla-music-lynxpardelle-com",
    "servicio-portadas-musicales.music.lynxpardelle.com": "draft-servicio-portadas-musicales-music-lynxpardelle-com",
    "servicio-portafolios-online.music.lynxpardelle.com": "draft-servicio-portafolios-online-music-lynxpardelle-com",
    "servicio-presskits-online.music.lynxpardelle.com": "draft-servicio-presskits-online-music-lynxpardelle-com",
    "servicio-sitios-web.music.lynxpardelle.com": "draft-servicio-sitios-web-music-lynxpardelle-com",
    "servicio-soundtracks.music.lynxpardelle.com": "draft-servicio-soundtracks-music-lynxpardelle-com",
    "servicio-videoclips.music.lynxpardelle.com": "draft-servicio-videoclips-music-lynxpardelle-com",
}
ISOLATED_PRODUCTION_REPOS = {
    "zooberiahsystems.com": "draft-zooberiahsystems-com",
    "dipsydoo.com.mx": "draft-dipsydoo-com-mx",
    **LYNX_OFFER_REPOS,
}

AUDIOVISUAL_RECOVERY_DOMAIN = "curso-produccion-audiovisual.music.lynxpardelle.com"
ACORDES_RECOVERY_DOMAIN = "masterclass-acordes.music.lynxpardelle.com"
ESTRUCTURA_RECOVERY_DOMAIN = "masterclass-estructura-musical.music.lynxpardelle.com"
RECOVERY_INCIDENTS = {
    "audiovisual": ("production", AUDIOVISUAL_RECOVERY_DOMAIN, 18),
    "acordes": ("test", ACORDES_RECOVERY_DOMAIN, 37),
    "estructura": ("test", ESTRUCTURA_RECOVERY_DOMAIN, 40),
}

CANONICAL_ACTIONS = ("createSite", "upsertDraft", "publishDraft", "getSite")
SAFE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
REPO_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
GITHUB_OWNER_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
DOMAIN_LABEL_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
ROLE_ARN_PATTERN = re.compile(r"^arn:(?P<partition>[^:]+):iam::(?P<account>\d{12}):role/(?P<name>[A-Za-z0-9+=,.@_/-]+)$")
MAX_ROLE_NAME_LENGTH = 64
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
CENTRAL_TIME = ZoneInfo("America/Mexico_City")
AUTHORING_REPOSITORY = "zoolanding-config-authoring"
TEST_STACK_NAME = "zoolanding-config-authoring-test"
TEST_FUNCTION_LOGICAL_ID = "ConfigAuthoringFunction"
RUNTIME_ARTIFACT_FILES = (
    "lambda_function.py",
    "server_policy_validation.py",
    "schemas/server-features/commerce.schema.json",
    "schemas/server-features/data-spaces.schema.json",
    "schemas/server-features/integration-bindings.schema.json",
    "schemas/server-features/notification-policies.schema.json",
    "schemas/server-features/protected-feature-bindings-v2.schema.json",
    "zoolanding_lambda_common.py",
)
MAX_DEPLOYED_ZIP_BYTES = 10 * 1024 * 1024
MAX_RUNTIME_FILE_BYTES = 2 * 1024 * 1024


class BootstrapError(RuntimeError):
    """Raised when the bootstrap cannot prove a required invariant."""


class S3OperationError(BootstrapError):
    """Report only a code-owned operation and failure family."""

    def __init__(self, operation: str, family: str):
        super().__init__(f"isolated S3 {operation} failed ({family})")
        self.operation = operation
        self.family = family


def _s3_failure_family(error: Exception) -> str:
    if isinstance(error, BootstrapError):
        return "timeout" if str(error) == "aws operation timed out" else "command_failure"
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        fields = response.get("Error")
        code = fields.get("Code") if isinstance(fields, dict) else None
        for family, codes in (
            ("precondition", ("PreconditionFailed", "ConditionalRequestConflict")),
            ("credentials", ("ExpiredToken", "InvalidAccessKeyId", "InvalidToken", "InvalidClientTokenId")),
            ("access", ("AccessDenied", "Forbidden", "SignatureDoesNotMatch")),
            ("not_found", ("NoSuchKey", "NoSuchVersion", "NoSuchBucket", "NotFound")),
            ("throttled", ("SlowDown", "Throttling", "ThrottlingException", "TooManyRequestsException")),
            ("timeout", ("RequestTimeout", "RequestTimeoutException")),
        ):
            if code in codes:
                return family
        metadata = response.get("ResponseMetadata")
        status = metadata.get("HTTPStatusCode") if isinstance(metadata, dict) else None
        if type(status) is int and 500 <= status <= 599:
            return "service"
    return {
        "ConnectTimeoutError": "timeout",
        "ReadTimeoutError": "timeout",
        "EndpointConnectionError": "connection",
        "ConnectionClosedError": "connection",
        "ProxyConnectionError": "connection",
        "ResponseStreamingError": "connection",
        "IncompleteReadError": "connection",
        "SSLError": "certificate",
        "NoCredentialsError": "credentials",
        "PartialCredentialsError": "credentials",
        "CredentialRetrievalError": "credentials",
    }.get(type(error).__name__, "unknown")


def canonical_json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def sha256_hex(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def verify_deployed_artifact(
    *,
    artifact_root: Path,
    deployed_zip: bytes,
    function_configuration: dict[str, Any],
    source_commit: str,
) -> dict[str, str]:
    if not re.fullmatch(r"[a-f0-9]{40}", source_commit):
        raise BootstrapError("test artifact source commit is invalid")
    if (
        not isinstance(deployed_zip, bytes)
        or not deployed_zip
        or len(deployed_zip) > MAX_DEPLOYED_ZIP_BYTES
        or not artifact_root.is_dir()
        or artifact_root.is_symlink()
    ):
        raise BootstrapError("test Lambda artifact is unavailable or unsafe")
    deployed_code_sha = base64.b64encode(hashlib.sha256(deployed_zip).digest()).decode("ascii")
    if function_configuration.get("CodeSha256") != deployed_code_sha:
        raise BootstrapError("deployed Lambda code hash differs from its downloaded package")

    expected_files = set(RUNTIME_ARTIFACT_FILES)
    artifact_files: dict[str, bytes] = {}
    for path in artifact_root.rglob("*"):
        if path.is_symlink():
            raise BootstrapError("test workflow artifact contains a symlink")
        if not path.is_file():
            continue
        relative = path.relative_to(artifact_root).as_posix()
        if relative not in expected_files or path.stat().st_size > MAX_RUNTIME_FILE_BYTES:
            raise BootstrapError("test workflow artifact inventory is not exact")
        artifact_files[relative] = path.read_bytes()
    if set(artifact_files) != expected_files:
        raise BootstrapError("test workflow artifact inventory is not exact")

    deployed_files: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(deployed_zip), "r") as archive:
            for info in archive.infolist():
                path = PurePosixPath(info.filename)
                if (
                    info.filename != path.as_posix()
                    or path.is_absolute()
                    or ".." in path.parts
                    or "\\" in info.filename
                    or stat.S_ISLNK(info.external_attr >> 16)
                ):
                    raise BootstrapError("deployed Lambda package path is unsafe")
                if info.is_dir():
                    continue
                if (
                    info.filename in deployed_files
                    or info.filename not in expected_files
                    or info.file_size > MAX_RUNTIME_FILE_BYTES
                ):
                    raise BootstrapError("deployed Lambda package inventory is not exact")
                deployed_files[info.filename] = archive.read(info)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise BootstrapError("deployed Lambda package is invalid") from exc
    if set(deployed_files) != expected_files or deployed_files != artifact_files:
        raise BootstrapError("deployed Lambda package differs from the exact test workflow artifact")

    manifest = {
        "version": 1,
        "sourceCommit": source_commit,
        "files": [
            {
                "path": path,
                "size": len(artifact_files[path]),
                "sha256": sha256_hex(artifact_files[path]),
            }
            for path in sorted(artifact_files)
        ],
    }
    return {
        "sourceCommit": source_commit,
        "manifestSha256": sha256_hex(canonical_json_bytes(manifest)),
        "lambdaCodeSha256": deployed_code_sha,
    }


def _is_reviewed_production_pair(domain: Any, repo: Any) -> bool:
    return isinstance(domain, str) and isinstance(repo, str) and ISOLATED_PRODUCTION_REPOS.get(domain) == repo


def _require_isolated_repository(
    registry: dict[str, Any], domain: str, repo: str, environment: str,
) -> None:
    if environment == "production" and not _is_reviewed_production_pair(domain, repo):
        raise BootstrapError("isolated production repository is not the reviewed target")
    if domain in LYNX_OFFER_REPOS and (
        LYNX_OFFER_REPOS[domain] != repo
        or registry.get("owner") != LYNX_OFFER_OWNER
        or _registered_repo_owner(registry, repo) != LYNX_OFFER_OWNER
    ):
        raise BootstrapError("isolated Lynx offer requires the reviewed GitHub repository identity")


def _strict_domain(value: Any) -> str:
    if not isinstance(value, str):
        raise BootstrapError("canonical draft domain is missing")
    domain = value.strip().lower().rstrip(".")
    if domain != value or len(domain) > 253 or "." not in domain:
        raise BootstrapError("canonical draft domain is invalid")
    if any(not DOMAIN_LABEL_PATTERN.fullmatch(label) for label in domain.split(".")):
        raise BootstrapError("canonical draft domain is invalid")
    return domain


def _strict_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not SAFE_ID_PATTERN.fullmatch(value):
        raise BootstrapError(f"{label} is invalid")
    return value


def _strict_repo(value: Any) -> str:
    if not isinstance(value, str) or not REPO_PATTERN.fullmatch(value):
        raise BootstrapError("canonical draft repository is invalid")
    return value


def _strict_owner(value: Any) -> str:
    if not isinstance(value, str) or not GITHUB_OWNER_PATTERN.fullmatch(value):
        raise BootstrapError("canonical registry owner is invalid")
    return value


def _load_json_file(path: Path, *, reject_duplicate_keys: bool = False) -> Any:
    def unique_object(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate JSON object keys")
        return value

    try:
        return json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
            object_pairs_hook=unique_object if reject_duplicate_keys else None,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise BootstrapError("JSON input is unavailable or invalid") from exc


def _registry_version(registry: Any) -> int:
    if not isinstance(registry, dict):
        raise BootstrapError("unsupported canonical draft registry")
    version = registry.get("version")
    if type(version) is not int or version not in {1, 2}:
        raise BootstrapError("unsupported canonical draft registry")
    return version


def _entry_deployment_environments(entry: dict[str, Any], registry_version: int) -> tuple[str, ...]:
    if registry_version == 1:
        if "deploymentEnvironments" in entry:
            raise BootstrapError("version 1 draft registry cannot declare deployment environments")
        return ENVIRONMENTS
    value = entry.get("deploymentEnvironments")
    if value == ["test"]:
        return ("test",)
    if value == ["test", "production"]:
        return ENVIRONMENTS
    raise BootstrapError("canonical draft deployment environments are invalid")


def _registered_repo_owner(registry: Any, repo: str) -> str:
    _registry_version(registry)
    default_owner = _strict_owner(registry.get("owner"))
    repo = _strict_repo(repo)
    drafts = registry.get("drafts")
    if not isinstance(drafts, list):
        raise BootstrapError("canonical draft registry is invalid")
    matches = [
        entry
        for entry in drafts
        if isinstance(entry, dict) and entry.get("repo") == repo
    ]
    if len(matches) != 1:
        raise BootstrapError("canonical draft repository is missing or duplicated")
    return _strict_owner(matches[0].get("owner", default_owner))


def build_scope_registry(
    registry: Any,
    *,
    expected_draft_count: int,
    tenant_overrides: dict[str, str],
    environment: Optional[str] = None,
) -> dict[str, Any]:
    registry_version = _registry_version(registry)
    if environment is not None and environment not in ENVIRONMENTS:
        raise BootstrapError("environment must be test or production")
    if registry_version == 2 and environment is None:
        raise BootstrapError("version 2 draft registry requires an environment")
    default_owner = _strict_owner(registry.get("owner"))
    drafts = registry.get("drafts")
    if not isinstance(drafts, list) or len(drafts) != expected_draft_count or expected_draft_count < 1:
        raise BootstrapError("canonical draft count does not match explicit review")

    scopes: list[dict[str, str]] = []
    domains: set[str] = set()
    repos: set[str] = set()
    for entry in drafts:
        if not isinstance(entry, dict):
            raise BootstrapError("canonical draft entry is invalid")
        domain = _strict_domain(entry.get("domain"))
        owner = _strict_owner(entry.get("owner", default_owner))
        repo = _strict_repo(entry.get("repo"))
        deployment_environments = _entry_deployment_environments(entry, registry_version)
        expected_url = f"https://github.com/{owner}/{repo}.git"
        if entry.get("githubUrl") != expected_url or entry.get("localPath") != f"drafts/{domain}":
            raise BootstrapError("canonical draft ownership fields disagree")
        if domain in domains or repo in repos:
            raise BootstrapError("canonical draft domain or repository is duplicated")
        domains.add(domain)
        repos.add(repo)
        tenant_id = _strict_id(tenant_overrides.get(domain, repo), "tenantId")
        draft_id = _strict_id(repo, "draftId")
        if environment is not None and environment not in deployment_environments:
            continue
        scopes.append({
            "domain": domain,
            "repo": repo,
            "tenantId": tenant_id,
            "draftId": draft_id,
        })

    unknown_overrides = set(tenant_overrides) - domains
    if unknown_overrides:
        raise BootstrapError("tenant override targets an unregistered draft")
    if not scopes:
        raise BootstrapError("canonical draft environment has no deployable scopes")
    scopes.sort(key=lambda entry: entry["domain"])
    return {"version": 1, "scopes": scopes}


def build_authz_rules(
    scope_registry: dict[str, Any],
    bindings: list[dict[str, str]],
    environment: str,
) -> list[dict[str, Any]]:
    if environment not in ENVIRONMENTS:
        raise BootstrapError("environment must be test or production")
    scopes = scope_registry.get("scopes")
    if scope_registry.get("version") != 1 or not isinstance(scopes, list) or not scopes:
        raise BootstrapError("scope registry is invalid")
    if len(bindings) != len(scopes):
        raise BootstrapError("role binding count does not match canonical scopes")

    bindings_by_domain: dict[str, dict[str, str]] = {}
    role_arns: set[str] = set()
    for binding in bindings:
        if not isinstance(binding, dict) or set(binding) != {"domain", "repo", "environment", "roleArn"}:
            raise BootstrapError("role binding shape is invalid")
        domain = _strict_domain(binding.get("domain"))
        if domain in bindings_by_domain:
            raise BootstrapError("role binding is duplicated")
        if binding.get("environment") != environment:
            raise BootstrapError("role binding environment mismatch")
        role_arn = binding.get("roleArn")
        if not isinstance(role_arn, str) or not ROLE_ARN_PATTERN.fullmatch(role_arn):
            raise BootstrapError("role binding ARN is invalid")
        if role_arn in role_arns:
            raise BootstrapError("one IAM role cannot bind multiple draft scopes")
        role_arns.add(role_arn)
        bindings_by_domain[domain] = binding

    canonical_domains = {entry.get("domain") for entry in scopes}
    if set(bindings_by_domain) != canonical_domains:
        raise BootstrapError("role bindings include missing or unregistered drafts")

    rules: list[dict[str, Any]] = []
    for scope in scopes:
        domain = _strict_domain(scope.get("domain"))
        repo = _strict_repo(scope.get("repo"))
        binding = bindings_by_domain[domain]
        if binding.get("repo") != repo:
            raise BootstrapError("role binding repository mismatch")
        rules.append({
            "roleArn": binding["roleArn"],
            "tenantId": _strict_id(scope.get("tenantId"), "tenantId"),
            "draftId": _strict_id(scope.get("draftId"), "draftId"),
            "domains": [domain],
            "environments": [environment],
            "actions": list(CANONICAL_ACTIONS),
        })
    return rules


def _one_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise BootstrapError(f"{label} is missing")
    return value


def require_environment_bucket(environment: str, bucket: str) -> None:
    if environment not in ENVIRONMENT_BUCKETS or bucket != ENVIRONMENT_BUCKETS[environment]:
        raise BootstrapError("environment and private config bucket do not match")


def require_production_scope_subset(test_scope_bytes: bytes, production_scope_bytes: bytes) -> None:
    _, test_scopes = _validated_scope_contract(test_scope_bytes)
    _, production_scopes = _validated_scope_contract(production_scope_bytes)
    if not set(production_scopes).issubset(test_scopes) or any(
        test_scopes.get(domain) != scope
        for domain, scope in production_scopes.items()
    ):
        raise BootstrapError("production scopes are not an exact subset of test scopes")


def _exact_parameter_map(stack: dict[str, Any]) -> dict[str, str]:
    parameters = stack.get("Parameters")
    if not isinstance(parameters, list):
        raise BootstrapError("test stack parameters are unavailable")
    result: dict[str, str] = {}
    for parameter in parameters:
        if (
            not isinstance(parameter, dict)
            or not isinstance(parameter.get("ParameterKey"), str)
            or not isinstance(parameter.get("ParameterValue"), str)
            or parameter["ParameterKey"] in result
        ):
            raise BootstrapError("test stack parameters are ambiguous")
        result[parameter["ParameterKey"]] = parameter["ParameterValue"]
    return result


def _stack_authoring_endpoint(stack: dict[str, Any]) -> str:
    outputs = stack.get("Outputs")
    if not isinstance(outputs, list):
        raise BootstrapError("test stack authoring endpoint output is unavailable")
    urls = [
        output.get("OutputValue")
        for output in outputs
        if isinstance(output, dict) and output.get("OutputKey") == "FunctionUrl"
    ]
    if (
        len(urls) != 1
        or not isinstance(urls[0], str)
        or not re.fullmatch(r"https://[a-z0-9]+\.lambda-url\.us-east-1\.on\.aws/", urls[0])
    ):
        raise BootstrapError("test stack authoring endpoint output is invalid")
    return urls[0]


def _normalize_authoring_endpoint(value: Any) -> str:
    if not isinstance(value, str) or value != value.strip():
        raise BootstrapError("test authoring endpoint is invalid")
    normalized = value.rstrip("/")
    if (
        not normalized
        or not re.fullmatch(
            r"https://[a-z0-9]+\.lambda-url\.us-east-1\.on\.aws",
            normalized,
        )
    ):
        raise BootstrapError("test authoring endpoint is invalid")
    return normalized


def _workflow_metadata(
    value: Any,
    *,
    expected_name: str,
    expected_path: str,
) -> int:
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("id"), int)
        or value["id"] < 1
        or value.get("name") != expected_name
        or value.get("path") != expected_path
        or value.get("state") != "active"
    ):
        raise BootstrapError("GitHub workflow identity is not exact and active")
    return value["id"]


def _aware_timestamp(value: Any, label: str) -> datetime:
    if not isinstance(value, str):
        raise BootstrapError(f"{label} is invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BootstrapError(f"{label} is invalid") from exc
    if parsed.tzinfo is None:
        raise BootstrapError(f"{label} has no timezone")
    return parsed


def _git_sha(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}", value) is not None


def _commit_tree(value: Any, expected_sha: str, label: str) -> str:
    tree = value.get("tree") if isinstance(value, dict) else None
    if (
        not isinstance(value, dict)
        or value.get("sha") != expected_sha
        or not isinstance(tree, dict)
        or not _git_sha(tree.get("sha"))
    ):
        raise BootstrapError(f"{label} is invalid")
    return tree["sha"]


def _validate_canary_dispatch_provenance(
    snapshot: dict[str, Any],
    *,
    owner: str,
    canary_repo: str,
    canary_commit_sha: str,
    canary_started: datetime,
) -> dict[str, Any]:
    expected_repo = f"{_strict_owner(owner)}/{_strict_repo(canary_repo)}"
    canary_commit = snapshot.get("canaryCommit")
    canary_tree = _commit_tree(canary_commit, canary_commit_sha, "test canary merge commit")
    parents = canary_commit.get("parents") if isinstance(canary_commit, dict) else None
    if (
        not isinstance(parents, list)
        or len(parents) != 2
        or any(not isinstance(parent, dict) or not _git_sha(parent.get("sha")) for parent in parents)
    ):
        raise BootstrapError("test canary merge commit must have exactly two parents")
    base_sha = parents[0]["sha"]
    dev_sha = parents[1]["sha"]

    dev_ref = snapshot.get("canaryDevRef")
    dev_object = dev_ref.get("object") if isinstance(dev_ref, dict) else None
    if (
        not isinstance(dev_object, dict)
        or dev_object.get("type") != "commit"
        or dev_object.get("sha") != dev_sha
    ):
        raise BootstrapError("test canary source is not the current dev tip")
    dev_tree = _commit_tree(snapshot.get("canaryDevCommit"), dev_sha, "test canary dev commit")
    if canary_tree != dev_tree:
        raise BootstrapError("test canary merge tree differs from its dev source tree")

    pulls = snapshot.get("canaryPulls")
    if not isinstance(pulls, list) or len(pulls) != 1 or not isinstance(pulls[0], dict):
        raise BootstrapError("test canary merge must have exactly one associated pull request")
    pull = pulls[0]
    base = pull.get("base")
    head = pull.get("head")
    base_repo = base.get("repo") if isinstance(base, dict) else None
    head_repo = head.get("repo") if isinstance(head, dict) else None
    merged_at = _aware_timestamp(pull.get("merged_at"), "test canary pull request merge time")
    if (
        not isinstance(pull.get("number"), int)
        or pull["number"] < 1
        or pull.get("state") != "closed"
        or pull.get("merge_commit_sha") != canary_commit_sha
        or not isinstance(base, dict)
        or base.get("ref") != "test"
        or base.get("sha") != base_sha
        or not isinstance(base_repo, dict)
        or base_repo.get("full_name") != expected_repo
        or not isinstance(head, dict)
        or head.get("ref") != "dev"
        or head.get("sha") != dev_sha
        or not isinstance(head_repo, dict)
        or head_repo.get("full_name") != expected_repo
        or merged_at >= canary_started
    ):
        raise BootstrapError("test canary pull request provenance is not exact")
    return {
        "pullRequest": pull["number"],
        "mergeCommit": canary_commit_sha,
        "baseCommit": base_sha,
        "devCommit": dev_sha,
        "tree": canary_tree,
    }


def validate_test_green_snapshot(
    snapshot: dict[str, Any],
    *,
    owner: str,
    test_commit: str,
    test_run_id: int,
    canary_repo: str,
    canary_run_id: int,
    expected_scope_bytes: bytes,
    expected_authz_bytes: bytes,
    canary_owner: Optional[str] = None,
) -> dict[str, Any]:
    if not isinstance(snapshot, dict) or not re.fullmatch(r"[a-f0-9]{40}", test_commit):
        raise BootstrapError("test deployment evidence context is invalid")
    owner = _strict_owner(owner)
    canary_owner = _strict_owner(canary_owner or owner)
    canary_repo = _strict_repo(canary_repo)
    if (
        not isinstance(test_run_id, int)
        or test_run_id < 1
        or not isinstance(canary_run_id, int)
        or canary_run_id < 1
    ):
        raise BootstrapError("test deployment run id is invalid")

    try:
        scope_contract = json.loads(expected_scope_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BootstrapError("test scope contract is invalid") from exc
    scopes = scope_contract.get("scopes") if isinstance(scope_contract, dict) else None
    matching_canary_scopes = [
        scope for scope in scopes or []
        if isinstance(scope, dict) and scope.get("repo") == canary_repo
    ]
    if len(matching_canary_scopes) != 1:
        raise BootstrapError("test canary repository is not one canonical draft scope")

    remote_ref = snapshot.get("remoteRef")
    run = snapshot.get("run")
    remote_object = remote_ref.get("object") if isinstance(remote_ref, dict) else None
    authoring_workflow_id = _workflow_metadata(
        snapshot.get("authoringWorkflow"),
        expected_name="Deploy Test",
        expected_path=".github/workflows/deploy-test.yml",
    )
    if (
        not isinstance(remote_ref, dict)
        or not isinstance(remote_object, dict)
        or remote_object.get("sha") != test_commit
        or remote_object.get("type") != "commit"
        or not isinstance(run, dict)
        or run.get("databaseId") != test_run_id
        or run.get("runAttempt") != 1
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or run.get("headSha") != test_commit
        or run.get("headBranch") != "test"
        or run.get("event") != "push"
        or run.get("workflowName") != "Deploy Test"
        or run.get("workflowId") != authoring_workflow_id
        or run.get("path") != ".github/workflows/deploy-test.yml"
    ):
        raise BootstrapError("GitHub test deployment evidence is not green and exact")

    canary_ref = snapshot.get("canaryRef")
    canary_object = canary_ref.get("object") if isinstance(canary_ref, dict) else None
    canary_run = snapshot.get("canaryRun")
    canary_workflow_id = _workflow_metadata(
        snapshot.get("canaryWorkflow"),
        expected_name="Deploy test draft",
        expected_path=".github/workflows/deploy-test.yml",
    )
    authoring_finished = _aware_timestamp(run.get("updatedAt"), "test workflow completion time")
    canary_started = _aware_timestamp(
        canary_run.get("createdAt") if isinstance(canary_run, dict) else None,
        "test canary start time",
    )
    endpoint_evidence = snapshot.get("canaryAuthoringEndpoint")
    if (
        not isinstance(endpoint_evidence, dict)
        or set(endpoint_evidence) != {"name", "value", "updatedAt"}
        or endpoint_evidence.get("name") != "AUTHORING_ENDPOINT"
    ):
        raise BootstrapError("test canary authoring endpoint evidence is invalid")
    endpoint_updated = _aware_timestamp(
        endpoint_evidence.get("updatedAt"),
        "test canary authoring endpoint update time",
    )
    if (
        not isinstance(canary_object, dict)
        or canary_object.get("type") != "commit"
        or not isinstance(canary_run, dict)
        or canary_run.get("databaseId") != canary_run_id
        or canary_run.get("runAttempt") != 1
        or canary_run.get("status") != "completed"
        or canary_run.get("conclusion") != "success"
        or canary_run.get("headSha") != canary_object.get("sha")
        or canary_run.get("headBranch") != "test"
        or canary_run.get("event") != "workflow_dispatch"
        or canary_run.get("workflowName") != "Deploy test draft"
        or canary_run.get("workflowId") != canary_workflow_id
        or canary_run.get("path") != ".github/workflows/deploy-test.yml"
        or authoring_finished >= canary_started
        or endpoint_updated >= canary_started
    ):
        raise BootstrapError("signed canonical draft test canary is not green and ordered")
    canary_provenance = _validate_canary_dispatch_provenance(
        snapshot,
        owner=canary_owner,
        canary_repo=canary_repo,
        canary_commit_sha=canary_run["headSha"],
        canary_started=canary_started,
    )

    stack_result = snapshot.get("stack")
    stacks = stack_result.get("Stacks") if isinstance(stack_result, dict) else None
    if not isinstance(stacks, list) or len(stacks) != 1 or not isinstance(stacks[0], dict):
        raise BootstrapError("test stack evidence is unavailable")
    stack = stacks[0]
    if stack.get("StackStatus") not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}:
        raise BootstrapError("test stack is not complete")
    expected_parameters = {
        "EnvironmentName": "test",
        "ManageStorageResources": "true",
        "ConfigTableName": "zoolanding-config-registry-test",
        "ConfigPayloadsBucketName": ENVIRONMENT_BUCKETS["test"],
        "LogLevel": "INFO",
        "DeployAuthzConfigS3Key": AUTHZ_KEY,
    }
    if _exact_parameter_map(stack) != expected_parameters:
        raise BootstrapError("test stack parameters do not match the reviewed environment")
    authoring_endpoint = _stack_authoring_endpoint(stack)
    if (
        _normalize_authoring_endpoint(endpoint_evidence.get("value"))
        != _normalize_authoring_endpoint(authoring_endpoint)
    ):
        raise BootstrapError("test canary authoring endpoint does not match the reviewed stack")

    resource_result = snapshot.get("stackResource")
    resource = resource_result.get("StackResourceDetail") if isinstance(resource_result, dict) else None
    function = snapshot.get("function")
    if (
        not isinstance(resource, dict)
        or resource.get("ResourceStatus") not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}
        or not isinstance(resource.get("PhysicalResourceId"), str)
        or not isinstance(function, dict)
        or function.get("FunctionName") != resource.get("PhysicalResourceId")
        or not isinstance(function.get("FunctionArn"), str)
        or not function.get("FunctionArn")
        or function.get("Runtime") != "python3.13"
        or function.get("State") != "Active"
        or function.get("LastUpdateStatus") != "Successful"
        or not isinstance(function.get("CodeSha256"), str)
        or not function.get("CodeSha256")
        or not isinstance(function.get("RevisionId"), str)
        or not function.get("RevisionId")
    ):
        raise BootstrapError("test Lambda deployment is not active and exact")
    function_url_config = snapshot.get("functionUrlConfig")
    if (
        not isinstance(function_url_config, dict)
        or function_url_config.get("FunctionArn") != function.get("FunctionArn")
        or function_url_config.get("FunctionUrl") != authoring_endpoint
        or function_url_config.get("AuthType") != "AWS_IAM"
        or function_url_config.get("InvokeMode") != "BUFFERED"
    ):
        raise BootstrapError("test Lambda Function URL is not exact and IAM-protected")
    expected_variables = {
        "CONFIG_TABLE_NAME": "zoolanding-config-registry-test",
        "CONFIG_PAYLOADS_BUCKET_NAME": ENVIRONMENT_BUCKETS["test"],
        "ENVIRONMENT_NAME": "test",
        "LOG_LEVEL": "INFO",
        "DEPLOY_AUTHZ_CONFIG_S3_KEY": AUTHZ_KEY,
    }
    function_environment = function.get("Environment")
    if (
        not isinstance(function_environment, dict)
        or function_environment.get("Variables") != expected_variables
    ):
        raise BootstrapError("test Lambda environment does not match the reviewed stack")
    artifact_evidence = snapshot.get("artifactEvidence")
    if (
        not isinstance(artifact_evidence, dict)
        or set(artifact_evidence) != {
            "sourceCommit", "manifestSha256", "lambdaCodeSha256",
            "artifactId", "artifactName",
        }
        or artifact_evidence.get("sourceCommit") != test_commit
        or not isinstance(artifact_evidence.get("manifestSha256"), str)
        or not SHA256_PATTERN.fullmatch(artifact_evidence["manifestSha256"])
        or artifact_evidence.get("lambdaCodeSha256") != function.get("CodeSha256")
        or type(artifact_evidence.get("artifactId")) is not int
        or artifact_evidence["artifactId"] < 1
        or artifact_evidence.get("artifactName")
        != _test_artifact_name(test_run_id, 1, test_commit)
    ):
        raise BootstrapError("test Lambda is not bound to the exact workflow artifact")

    state = snapshot.get("bucketState")
    if state != {
        "versioning": "Enabled",
        "ownership": "BucketOwnerEnforced",
        "publicAccessBlock": True,
    }:
        raise BootstrapError("test private bucket controls are not exact")
    scope_head = snapshot.get("scopeHead")
    authz_head = snapshot.get("authzHead")
    if not isinstance(scope_head, dict) or not isinstance(authz_head, dict):
        raise BootstrapError("test private object metadata is unavailable")
    _require_exact_object_metadata(scope_head, expected_scope_bytes)
    _require_exact_object_metadata(authz_head, expected_authz_bytes)
    expected_canary_binding = {
        "scopeVersionId": scope_head.get("versionId"),
        "scopeSha256": sha256_hex(expected_scope_bytes),
        "authzVersionId": authz_head.get("versionId"),
        "authzSha256": sha256_hex(expected_authz_bytes),
    }
    if snapshot.get("canaryBinding") != expected_canary_binding:
        raise BootstrapError("test canary is not bound to the current private bundle")
    if (
        _aware_timestamp(scope_head.get("lastModified"), "test scope last-modified time") >= canary_started
        or _aware_timestamp(authz_head.get("lastModified"), "test authorization last-modified time") >= canary_started
    ):
        raise BootstrapError("test canary predates the current private bundle")
    if (
        snapshot.get("scopeCurrent") != expected_scope_bytes
        or snapshot.get("scopeVersioned") != expected_scope_bytes
        or snapshot.get("authzCurrent") != expected_authz_bytes
        or snapshot.get("authzVersioned") != expected_authz_bytes
        or snapshot.get("unsignedApiStatus") != 403
    ):
        raise BootstrapError("test private readback or unsigned API probe is not exact")

    final_state = snapshot.get("finalState")
    stable_keys = {
        "remoteRef",
        "authoringWorkflow",
        "run",
        "canaryRef",
        "canaryWorkflow",
        "canaryRun",
        "canaryCommit",
        "canaryDevRef",
        "canaryDevCommit",
        "canaryPulls",
        "canaryAuthoringEndpoint",
        "stack",
        "stackResource",
        "function",
        "functionUrlConfig",
        "bucketState",
        "scopeHead",
        "authzHead",
        "scopeCurrent",
        "authzCurrent",
        "unsignedApiStatus",
    }
    if not isinstance(final_state, dict) or set(final_state) != stable_keys:
        raise BootstrapError("final test evidence revalidation is unavailable")
    if any(final_state.get(key) != snapshot.get(key) for key in stable_keys):
        raise BootstrapError("test evidence changed during final revalidation")

    return {
        "version": 1,
        "testCommit": test_commit,
        "testRunId": test_run_id,
        "workflow": {"status": "completed", "conclusion": "success"},
        "signedCanary": {
            "repo": canary_repo,
            "runId": canary_run_id,
            "headSha": canary_run["headSha"],
            "status": "completed",
            "conclusion": "success",
            "authoringEndpointSha256": sha256_hex(
                _normalize_authoring_endpoint(authoring_endpoint).encode("utf-8")
            ),
            "authoringEndpointVariableUpdatedAt": endpoint_evidence["updatedAt"],
            "provenance": canary_provenance,
            "testBundle": expected_canary_binding,
        },
        "stack": {"name": TEST_STACK_NAME, "status": stack["StackStatus"]},
        "lambda": {
            "codeSha256": function["CodeSha256"],
            "revisionId": function["RevisionId"],
            "artifactManifestSha256": artifact_evidence["manifestSha256"],
            "artifactId": artifact_evidence["artifactId"],
            "artifactName": artifact_evidence["artifactName"],
            "sourceCommit": artifact_evidence["sourceCommit"],
        },
        "scope": {
            "etag": scope_head.get("etag"),
            "versionId": scope_head.get("versionId"),
            "sha256": sha256_hex(expected_scope_bytes),
        },
        "authz": {
            "etag": authz_head.get("etag"),
            "versionId": authz_head.get("versionId"),
            "sha256": sha256_hex(expected_authz_bytes),
        },
        "authoringEndpointSha256": sha256_hex(authoring_endpoint.encode("utf-8")),
        "unsignedApiStatus": 403,
    }


def require_approved_test_evidence(evidence: dict[str, Any], approved_sha256: str) -> None:
    _require_approved_hash(
        approved_sha256,
        canonical_json_bytes(evidence),
        "test green evidence",
    )


def _unsigned_api_status(api_url: str) -> int:
    request = urllib_request.Request(
        api_url,
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib_request.urlopen(request, timeout=15) as response:
            return int(response.status)
    except urllib_error.HTTPError as exc:
        return int(exc.code)
    except (urllib_error.URLError, TimeoutError, OSError) as exc:
        raise BootstrapError("unsigned test API probe failed") from exc


def _rest_run_evidence(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BootstrapError("GitHub workflow run evidence is unavailable")
    return {
        "databaseId": value.get("id"),
        "runAttempt": value.get("run_attempt"),
        "status": value.get("status"),
        "conclusion": value.get("conclusion"),
        "headSha": value.get("head_sha"),
        "headBranch": value.get("head_branch"),
        "event": value.get("event"),
        "workflowName": value.get("name"),
        "workflowId": value.get("workflow_id"),
        "path": value.get("path"),
        "createdAt": value.get("created_at"),
        "updatedAt": value.get("updated_at"),
    }


def _download_deployed_zip(location: Any) -> bytes:
    if not isinstance(location, str) or not location.startswith("https://"):
        raise BootstrapError("deployed Lambda package location is unavailable")
    try:
        with urllib_request.urlopen(location, timeout=30) as response:
            payload = response.read(MAX_DEPLOYED_ZIP_BYTES + 1)
    except (urllib_error.URLError, TimeoutError, OSError) as exc:
        raise BootstrapError("deployed Lambda package could not be downloaded") from exc
    if not payload or len(payload) > MAX_DEPLOYED_ZIP_BYTES:
        raise BootstrapError("deployed Lambda package exceeds the review limit")
    return payload


def _test_artifact_name(run_id: Any, run_attempt: Any, source_commit: Any) -> str:
    if (
        type(run_id) is not int
        or run_id < 1
        or type(run_attempt) is not int
        or run_attempt != 1
        or not isinstance(source_commit, str)
        or not re.fullmatch(r"[a-f0-9]{40}", source_commit)
    ):
        raise BootstrapError("test artifact run identity is invalid")
    return f"config-authoring-test-{run_id}-{run_attempt}-{source_commit}"


def collect_artifact_evidence(
    *,
    runner: "CommandRunner",
    owner: str,
    profile: str,
    region: str,
    test_commit: str,
    test_run_id: int,
    test_run_attempt: int,
    function_name: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    artifact_name = _test_artifact_name(test_run_id, test_run_attempt, test_commit)
    artifact_result = runner.run_json([
        "gh", "api",
        f"repos/{owner}/{AUTHORING_REPOSITORY}/actions/runs/{test_run_id}/artifacts",
        "--method", "GET",
        "-f", "per_page=100",
    ])
    artifacts = artifact_result.get("artifacts") if isinstance(artifact_result, dict) else None
    total_count = artifact_result.get("total_count") if isinstance(artifact_result, dict) else None
    matches = [
        artifact for artifact in artifacts or []
        if isinstance(artifact, dict) and artifact.get("name") == artifact_name
    ]
    if (
        not isinstance(artifacts, list)
        or type(total_count) is not int
        or total_count != 1
        or len(artifacts) != 1
        or len(matches) != 1
        or matches[0].get("expired") is not False
        or type(matches[0].get("id")) is not int
        or matches[0]["id"] < 1
        or type(matches[0].get("size_in_bytes")) is not int
        or matches[0]["size_in_bytes"] < 1
        or matches[0]["size_in_bytes"] > MAX_DEPLOYED_ZIP_BYTES
        or not isinstance(matches[0].get("workflow_run"), dict)
        or matches[0]["workflow_run"].get("id") != test_run_id
        or matches[0]["workflow_run"].get("head_branch") != "test"
        or matches[0]["workflow_run"].get("head_sha") != test_commit
    ):
        raise BootstrapError("exact test workflow artifact metadata is unavailable")
    function_result = runner.run_json([
        "aws", "lambda", "get-function", "--profile", profile,
        "--region", region, "--function-name", function_name,
        "--output", "json", "--no-cli-pager",
    ])
    configuration = (
        function_result.get("Configuration") if isinstance(function_result, dict) else None
    )
    code = function_result.get("Code") if isinstance(function_result, dict) else None
    if not isinstance(configuration, dict) or not isinstance(code, dict):
        raise BootstrapError("deployed Lambda function evidence is unavailable")
    deployed_zip = _download_deployed_zip(code.get("Location"))

    with tempfile.TemporaryDirectory(prefix="zoolanding-test-artifact-") as directory:
        download_root = Path(directory)
        runner.run([
            "gh", "run", "download", str(test_run_id),
            "--repo", f"{owner}/{AUTHORING_REPOSITORY}",
            "--name", artifact_name,
            "--dir", str(download_root),
        ], timeout=120)
        candidates = [
            path for path in download_root.rglob(TEST_FUNCTION_LOGICAL_ID)
            if path.is_dir() and not path.is_symlink()
        ]
        if len(candidates) != 1:
            raise BootstrapError("exact test workflow Lambda artifact is unavailable")
        artifact_evidence = verify_deployed_artifact(
            artifact_root=candidates[0],
            deployed_zip=deployed_zip,
            function_configuration=configuration,
            source_commit=test_commit,
        )
    return configuration, {
        **artifact_evidence,
        "artifactId": matches[0]["id"],
        "artifactName": artifact_name,
    }


def collect_test_green_evidence(
    *,
    runner: "CommandRunner",
    s3: Any,
    owner: str,
    account_id: str,
    profile: str,
    region: str,
    test_commit: str,
    test_run_id: int,
    canary_repo: str,
    canary_run_id: int,
    expected_scope_bytes: bytes,
    expected_authz_bytes: bytes,
    canary_owner: Optional[str] = None,
) -> dict[str, Any]:
    owner = _strict_owner(owner)
    canary_owner = _strict_owner(canary_owner or owner)
    remote_ref = runner.run_json([
        "gh", "api", f"repos/{owner}/{AUTHORING_REPOSITORY}/git/ref/heads/test",
    ])
    authoring_workflow = runner.run_json([
        "gh", "api",
        f"repos/{owner}/{AUTHORING_REPOSITORY}/actions/workflows/deploy-test.yml",
    ])
    run = _rest_run_evidence(runner.run_json([
        "gh", "api", f"repos/{owner}/{AUTHORING_REPOSITORY}/actions/runs/{test_run_id}",
    ]))
    canary_repo = _strict_repo(canary_repo)
    canary_ref = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/ref/heads/test",
    ])
    canary_workflow = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/actions/workflows/deploy-test.yml",
    ])
    canary_run = _rest_run_evidence(runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/actions/runs/{canary_run_id}",
    ]))
    canary_commit_sha = canary_run.get("headSha") if isinstance(canary_run, dict) else None
    if not _git_sha(canary_commit_sha):
        raise BootstrapError("test canary run commit is invalid")
    canary_commit = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/commits/{canary_commit_sha}",
    ])
    canary_dev_ref = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/ref/heads/dev",
    ])
    canary_dev_object = (
        canary_dev_ref.get("object") if isinstance(canary_dev_ref, dict) else None
    )
    canary_dev_sha = (
        canary_dev_object.get("sha") if isinstance(canary_dev_object, dict) else None
    )
    if not _git_sha(canary_dev_sha):
        raise BootstrapError("test canary dev ref is invalid")
    canary_dev_commit = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/commits/{canary_dev_sha}",
    ])
    canary_pulls = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/commits/{canary_commit_sha}/pulls",
    ])
    canary_authoring_endpoint = _github_environment_variable_evidence(
        runner,
        canary_owner,
        canary_repo,
        "test",
        "AUTHORING_ENDPOINT",
    )
    stack = runner.run_json([
        "aws", "cloudformation", "describe-stacks", "--profile", profile,
        "--region", region, "--stack-name", TEST_STACK_NAME,
        "--output", "json", "--no-cli-pager",
    ])
    stacks = stack.get("Stacks") if isinstance(stack, dict) else None
    if not isinstance(stacks, list) or len(stacks) != 1 or not isinstance(stacks[0], dict):
        raise BootstrapError("test stack evidence is unavailable")
    authoring_endpoint = _stack_authoring_endpoint(stacks[0])
    stack_resource = runner.run_json([
        "aws", "cloudformation", "describe-stack-resource", "--profile", profile,
        "--region", region, "--stack-name", TEST_STACK_NAME,
        "--logical-resource-id", TEST_FUNCTION_LOGICAL_ID,
        "--output", "json", "--no-cli-pager",
    ])
    resource = (
        stack_resource.get("StackResourceDetail")
        if isinstance(stack_resource, dict)
        else None
    )
    function_name = resource.get("PhysicalResourceId") if isinstance(resource, dict) else None
    if not isinstance(function_name, str) or not function_name:
        raise BootstrapError("test Lambda resource evidence is unavailable")
    function_url_config = runner.run_json([
        "aws", "lambda", "get-function-url-config", "--profile", profile,
        "--region", region, "--function-name", function_name,
        "--output", "json", "--no-cli-pager",
    ])
    function, artifact_evidence = collect_artifact_evidence(
        runner=runner,
        owner=owner,
        profile=profile,
        region=region,
        test_commit=test_commit,
        test_run_id=test_run_id,
        test_run_attempt=run.get("runAttempt") if isinstance(run, dict) else None,
        function_name=function_name,
    )

    bucket = ENVIRONMENT_BUCKETS["test"]
    scope_head = s3.head_object(bucket, SCOPE_KEY, account_id)
    authz_head = s3.head_object(bucket, AUTHZ_KEY, account_id)
    if scope_head is None or authz_head is None:
        raise BootstrapError("test private scope or authorization object is missing")
    snapshot = {
        "remoteRef": remote_ref,
        "authoringWorkflow": authoring_workflow,
        "run": run,
        "canaryRef": canary_ref,
        "canaryWorkflow": canary_workflow,
        "canaryRun": canary_run,
        "canaryCommit": canary_commit,
        "canaryDevRef": canary_dev_ref,
        "canaryDevCommit": canary_dev_commit,
        "canaryPulls": canary_pulls,
        "canaryAuthoringEndpoint": canary_authoring_endpoint,
        "stack": stack,
        "stackResource": stack_resource,
        "function": function,
        "functionUrlConfig": function_url_config,
        "artifactEvidence": artifact_evidence,
        "bucketState": s3.bucket_state(bucket, account_id),
        "scopeHead": scope_head,
        "authzHead": authz_head,
        "canaryBinding": {
            "scopeVersionId": scope_head.get("versionId"),
            "scopeSha256": sha256_hex(expected_scope_bytes),
            "authzVersionId": authz_head.get("versionId"),
            "authzSha256": sha256_hex(expected_authz_bytes),
        },
        "scopeCurrent": s3.get_object(bucket, SCOPE_KEY, account_id),
        "scopeVersioned": s3.get_object(bucket, SCOPE_KEY, account_id, scope_head["versionId"]),
        "authzCurrent": s3.get_object(bucket, AUTHZ_KEY, account_id),
        "authzVersioned": s3.get_object(bucket, AUTHZ_KEY, account_id, authz_head["versionId"]),
        "unsignedApiStatus": _unsigned_api_status(authoring_endpoint),
    }

    final_remote_ref = runner.run_json([
        "gh", "api", f"repos/{owner}/{AUTHORING_REPOSITORY}/git/ref/heads/test",
    ])
    final_authoring_workflow = runner.run_json([
        "gh", "api",
        f"repos/{owner}/{AUTHORING_REPOSITORY}/actions/workflows/deploy-test.yml",
    ])
    final_run = _rest_run_evidence(runner.run_json([
        "gh", "api", f"repos/{owner}/{AUTHORING_REPOSITORY}/actions/runs/{test_run_id}",
    ]))
    final_canary_ref = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/ref/heads/test",
    ])
    final_canary_workflow = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/actions/workflows/deploy-test.yml",
    ])
    final_canary_run = _rest_run_evidence(runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/actions/runs/{canary_run_id}",
    ]))
    final_canary_object = (
        final_canary_ref.get("object") if isinstance(final_canary_ref, dict) else None
    )
    final_canary_sha = (
        final_canary_object.get("sha") if isinstance(final_canary_object, dict) else None
    )
    if not _git_sha(final_canary_sha):
        raise BootstrapError("final test canary ref is invalid")
    final_canary_commit = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/commits/{final_canary_sha}",
    ])
    final_canary_dev_ref = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/ref/heads/dev",
    ])
    final_canary_dev_object = (
        final_canary_dev_ref.get("object")
        if isinstance(final_canary_dev_ref, dict)
        else None
    )
    final_canary_dev_sha = (
        final_canary_dev_object.get("sha")
        if isinstance(final_canary_dev_object, dict)
        else None
    )
    if not _git_sha(final_canary_dev_sha):
        raise BootstrapError("final test canary dev ref is invalid")
    final_canary_dev_commit = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/git/commits/{final_canary_dev_sha}",
    ])
    final_canary_pulls = runner.run_json([
        "gh", "api", f"repos/{canary_owner}/{canary_repo}/commits/{final_canary_sha}/pulls",
    ])
    final_canary_authoring_endpoint = _github_environment_variable_evidence(
        runner,
        canary_owner,
        canary_repo,
        "test",
        "AUTHORING_ENDPOINT",
    )
    final_stack = runner.run_json([
        "aws", "cloudformation", "describe-stacks", "--profile", profile,
        "--region", region, "--stack-name", TEST_STACK_NAME,
        "--output", "json", "--no-cli-pager",
    ])
    final_stacks = final_stack.get("Stacks") if isinstance(final_stack, dict) else None
    if (
        not isinstance(final_stacks, list)
        or len(final_stacks) != 1
        or not isinstance(final_stacks[0], dict)
    ):
        raise BootstrapError("final test stack evidence is unavailable")
    final_authoring_endpoint = _stack_authoring_endpoint(final_stacks[0])
    final_stack_resource = runner.run_json([
        "aws", "cloudformation", "describe-stack-resource", "--profile", profile,
        "--region", region, "--stack-name", TEST_STACK_NAME,
        "--logical-resource-id", TEST_FUNCTION_LOGICAL_ID,
        "--output", "json", "--no-cli-pager",
    ])
    final_resource = (
        final_stack_resource.get("StackResourceDetail")
        if isinstance(final_stack_resource, dict)
        else None
    )
    final_function_name = (
        final_resource.get("PhysicalResourceId") if isinstance(final_resource, dict) else None
    )
    if not isinstance(final_function_name, str) or not final_function_name:
        raise BootstrapError("final test Lambda resource evidence is unavailable")
    final_function_result = runner.run_json([
        "aws", "lambda", "get-function", "--profile", profile,
        "--region", region, "--function-name", final_function_name,
        "--output", "json", "--no-cli-pager",
    ])
    final_function = (
        final_function_result.get("Configuration")
        if isinstance(final_function_result, dict)
        else None
    )
    if not isinstance(final_function, dict):
        raise BootstrapError("final test Lambda configuration is unavailable")
    final_function_url_config = runner.run_json([
        "aws", "lambda", "get-function-url-config", "--profile", profile,
        "--region", region, "--function-name", final_function_name,
        "--output", "json", "--no-cli-pager",
    ])
    final_scope_head = s3.head_object(bucket, SCOPE_KEY, account_id)
    final_authz_head = s3.head_object(bucket, AUTHZ_KEY, account_id)
    if final_scope_head is None or final_authz_head is None:
        raise BootstrapError("final test private scope or authorization object is missing")
    snapshot["finalState"] = {
        "remoteRef": final_remote_ref,
        "authoringWorkflow": final_authoring_workflow,
        "run": final_run,
        "canaryRef": final_canary_ref,
        "canaryWorkflow": final_canary_workflow,
        "canaryRun": final_canary_run,
        "canaryCommit": final_canary_commit,
        "canaryDevRef": final_canary_dev_ref,
        "canaryDevCommit": final_canary_dev_commit,
        "canaryPulls": final_canary_pulls,
        "canaryAuthoringEndpoint": final_canary_authoring_endpoint,
        "stack": final_stack,
        "stackResource": final_stack_resource,
        "function": final_function,
        "functionUrlConfig": final_function_url_config,
        "bucketState": s3.bucket_state(bucket, account_id),
        "scopeHead": final_scope_head,
        "authzHead": final_authz_head,
        "scopeCurrent": s3.get_object(bucket, SCOPE_KEY, account_id),
        "authzCurrent": s3.get_object(bucket, AUTHZ_KEY, account_id),
        "unsignedApiStatus": _unsigned_api_status(final_authoring_endpoint),
    }
    return validate_test_green_snapshot(
        snapshot,
        owner=owner,
        test_commit=test_commit,
        test_run_id=test_run_id,
        canary_repo=canary_repo,
        canary_run_id=canary_run_id,
        expected_scope_bytes=expected_scope_bytes,
        expected_authz_bytes=expected_authz_bytes,
        canary_owner=canary_owner,
    )


def _deployment_role_name(domain: str, environment: str) -> str:
    # Match the hub's roleNameFor for a strictly validated canonical domain.
    domain_slug = re.sub(r"[^a-z0-9]+", "-", domain)
    stem = f"draft-{domain_slug}"
    suffix = f"-{environment}-deploy"
    name = f"{stem}{suffix}"
    if len(name) <= MAX_ROLE_NAME_LENGTH:
        return name

    digest = sha256_hex(domain.encode("ascii"))[:16]
    stem_length = MAX_ROLE_NAME_LENGTH - len(suffix) - len(digest) - 1
    return f"{stem[:stem_length].rstrip('-')}-{digest}{suffix}"


def verify_role_evidence(
    *,
    owner: str,
    domain: str,
    repo: str,
    environment: str,
    account_id: str,
    evidence: dict[str, Any],
    oidc_subject: Optional[str] = None,
) -> dict[str, str]:
    owner = _strict_owner(owner)
    domain = _strict_domain(domain)
    repo = _strict_repo(repo)
    if environment not in ENVIRONMENTS or not re.fullmatch(r"\d{12}", account_id):
        raise BootstrapError("role verification context is invalid")
    github = evidence.get("github")
    iam = evidence.get("iam")
    if not isinstance(github, dict) or not isinstance(iam, dict):
        raise BootstrapError("role evidence is incomplete")
    role_arn = _one_string(github.get("AWS_ROLE_ARN"), "GitHub AWS_ROLE_ARN")
    match = ROLE_ARN_PATTERN.fullmatch(role_arn)
    expected_role_name = _deployment_role_name(domain, environment)
    if (
        github.get("DRAFT_DOMAIN") != domain
        or match is None
        or match.group("partition") != "aws"
        or match.group("account") != account_id
        or match.group("name") != expected_role_name
        or iam.get("Arn") != role_arn
        or iam.get("RoleName") != expected_role_name
    ):
        raise BootstrapError("GitHub and IAM role evidence disagree")

    trust = iam.get("AssumeRolePolicyDocument")
    statements = trust.get("Statement") if isinstance(trust, dict) else None
    if isinstance(statements, dict):
        statements = [statements]
    if not isinstance(statements, list) or len(statements) != 1 or not isinstance(statements[0], dict):
        raise BootstrapError("IAM role trust must contain one exact statement")
    statement = statements[0]
    principal = statement.get("Principal")
    condition = statement.get("Condition")
    equals = condition.get("StringEquals") if isinstance(condition, dict) else None
    expected_branch = "test" if environment == "test" else "main"
    expected_subject = _validated_github_oidc_subject(
        oidc_subject or f"repo:{owner}/{repo}:environment:{environment}",
        owner=owner,
        repo=repo,
        environment=environment,
    )
    expected_equals = {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:ref": f"refs/heads/{expected_branch}",
        "token.actions.githubusercontent.com:sub": expected_subject,
    }
    if (
        set(statement) != {"Effect", "Principal", "Action", "Condition"}
        or statement.get("Effect") != "Allow"
        or statement.get("Action") != "sts:AssumeRoleWithWebIdentity"
        or not isinstance(principal, dict)
        or set(principal) != {"Federated"}
        or principal.get("Federated") != f"arn:aws:iam::{account_id}:oidc-provider/token.actions.githubusercontent.com"
        or not isinstance(condition, dict)
        or set(condition) != {"StringEquals"}
        or not isinstance(equals, dict)
        or equals != expected_equals
    ):
        raise BootstrapError("IAM role GitHub OIDC trust is not exact")
    return {"domain": domain, "repo": repo, "environment": environment, "roleArn": role_arn}


class CommandRunner:
    def run(self, arguments: list[str], *, timeout: int = 60) -> None:
        environment = os.environ.copy()
        environment["AWS_PAGER"] = ""
        environment["GH_PAGER"] = ""
        try:
            completed = subprocess.run(
                arguments,
                check=False,
                capture_output=True,
                text=True,
                env=environment,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise BootstrapError(f"required command is unavailable: {arguments[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise BootstrapError(f"{arguments[0]} operation timed out") from exc
        if completed.returncode != 0:
            raise BootstrapError(f"{arguments[0]} operation failed")

    def run_json(self, arguments: list[str], *, allow_not_found: bool = False) -> Optional[Any]:
        environment = os.environ.copy()
        environment["AWS_PAGER"] = ""
        environment["GH_PAGER"] = ""
        try:
            completed = subprocess.run(
                arguments,
                check=False,
                capture_output=True,
                text=True,
                env=environment,
                timeout=60,
            )
        except FileNotFoundError as exc:
            raise BootstrapError(f"required command is unavailable: {arguments[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise BootstrapError(f"{arguments[0]} operation timed out") from exc
        if completed.returncode != 0:
            error_text = completed.stderr or ""
            if allow_not_found and any(marker in error_text for marker in ("404", "Not Found", "NoSuchKey")):
                return None
            raise BootstrapError(f"{arguments[0]} operation failed")
        try:
            return json.loads(completed.stdout or "{}")
        except json.JSONDecodeError as exc:
            raise BootstrapError(f"{arguments[0]} returned invalid JSON") from exc


def _github_variables(runner: CommandRunner, owner: str, repo: str, environment: str) -> dict[str, str]:
    result = runner.run_json([
        "gh", "variable", "list", "--repo", f"{owner}/{repo}", "--env", environment,
        "--json", "name,value",
    ])
    if not isinstance(result, list):
        raise BootstrapError("GitHub environment variables are unavailable")
    variables: dict[str, str] = {}
    for entry in result:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("name"), str)
            or not isinstance(entry.get("value"), str)
        ):
            raise BootstrapError("GitHub environment variable response is invalid")
        if entry["name"] in variables:
            raise BootstrapError("GitHub environment variable response is ambiguous")
        variables[entry["name"]] = entry.get("value")
    return variables


def _validated_github_oidc_subject_prefix(value: Any, *, owner: str, repo: str) -> tuple[str, bool]:
    owner = _strict_owner(owner)
    repo = _strict_repo(repo)
    if value == f"repo:{owner}/{repo}":
        return value, False
    if not isinstance(value, str):
        raise BootstrapError("GitHub OIDC subject prefix is invalid")
    immutable = re.fullmatch(
        r"repo:(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)@"
        r"(?P<owner_id>[1-9][0-9]*)/(?P<repo>[A-Za-z0-9._-]{1,100})@"
        r"(?P<repo_id>[1-9][0-9]*)",
        value,
    )
    if (
        immutable is None
        or immutable.group("owner").casefold() != owner.casefold()
        or immutable.group("repo").casefold() != repo.casefold()
    ):
        raise BootstrapError("GitHub OIDC subject prefix is invalid")
    return value, True


def _validated_github_oidc_subject(
    value: Any,
    *,
    owner: str,
    repo: str,
    environment: str,
) -> str:
    if environment not in ENVIRONMENTS or not isinstance(value, str):
        raise BootstrapError("GitHub OIDC subject is invalid")
    suffix = f":environment:{environment}"
    if not value.endswith(suffix):
        raise BootstrapError("GitHub OIDC subject is invalid")
    _validated_github_oidc_subject_prefix(value[:-len(suffix)], owner=owner, repo=repo)
    return value


def _github_oidc_subject(
    runner: CommandRunner,
    owner: str,
    repo: str,
    environment: str,
) -> str:
    owner = _strict_owner(owner)
    repo = _strict_repo(repo)
    if environment not in ENVIRONMENTS:
        raise BootstrapError("GitHub environment is invalid")
    result = runner.run_json([
        "gh", "api", f"repos/{owner}/{repo}/actions/oidc/customization/sub",
        "-H", "Accept: application/vnd.github+json",
        "-H", "X-GitHub-Api-Version: 2026-03-10",
    ])
    if (
        not isinstance(result, dict)
        or result.get("use_default") is not True
        or (
            "use_immutable_subject" in result
            and not isinstance(result.get("use_immutable_subject"), bool)
        )
    ):
        raise BootstrapError("GitHub OIDC customization is invalid")
    prefix, immutable = _validated_github_oidc_subject_prefix(
        result.get("sub_claim_prefix"),
        owner=owner,
        repo=repo,
    )
    if result.get("use_immutable_subject") is True and not immutable:
        raise BootstrapError("GitHub OIDC subject mode is inconsistent")
    return f"{prefix}:environment:{environment}"


def _github_environment_variable_evidence(
    runner: CommandRunner,
    owner: str,
    repo: str,
    environment: str,
    variable_name: str,
) -> dict[str, str]:
    owner = _strict_owner(owner)
    repo = _strict_repo(repo)
    if environment not in {"test", "production"}:
        raise BootstrapError("GitHub environment is invalid")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", variable_name):
        raise BootstrapError("GitHub environment variable name is invalid")
    result = runner.run_json([
        "gh", "api",
        f"repos/{owner}/{repo}/environments/{environment}/variables/{variable_name}",
    ])
    if (
        not isinstance(result, dict)
        or result.get("name") != variable_name
        or not isinstance(result.get("value"), str)
        or not isinstance(result.get("updated_at"), str)
    ):
        raise BootstrapError("GitHub environment variable evidence is unavailable")
    return {
        "name": variable_name,
        "value": result["value"],
        "updatedAt": result["updated_at"],
    }


def collect_verified_bindings(
    registry: dict[str, Any],
    *,
    environment: str,
    profile: str,
    account_id: str,
    runner: CommandRunner,
    domain: Optional[str] = None,
) -> list[dict[str, str]]:
    registry_version = _registry_version(registry)
    if environment not in ENVIRONMENTS:
        raise BootstrapError("environment must be test or production")
    default_owner = _strict_owner(registry.get("owner"))
    drafts = registry.get("drafts")
    if not isinstance(drafts, list):
        raise BootstrapError("canonical draft registry is invalid")
    isolated = domain is not None
    if isolated:
        domain = _strict_domain(domain)
        if environment == "production" and domain not in ISOLATED_PRODUCTION_REPOS:
            raise BootstrapError("isolated production onboarding is limited to the reviewed domain")
        reviewed = build_scope_registry(
            registry, expected_draft_count=len(drafts), tenant_overrides={}, environment=environment,
        )
        if [scope for scope in reviewed["scopes"] if scope["domain"] == domain] == []:
            raise BootstrapError("isolated domain is not deployable in the selected environment")
        drafts = [entry for entry in drafts if entry["domain"] == domain]
        if len(drafts) != 1:
            raise BootstrapError("isolated domain must select exactly one registered draft")
        _require_isolated_repository(registry, domain, drafts[0]["repo"], environment)
    bindings: list[dict[str, str]] = []
    for entry in drafts:
        if not isinstance(entry, dict):
            raise BootstrapError("canonical draft entry is invalid")
        domain = _strict_domain(entry.get("domain"))
        owner = _strict_owner(entry.get("owner", default_owner))
        repo = _strict_repo(entry.get("repo"))
        if environment not in _entry_deployment_environments(entry, registry_version):
            continue
        oidc_subject = _github_oidc_subject(runner, owner, repo, environment)
        github = _github_variables(runner, owner, repo, environment)
        role_arn = github.get("AWS_ROLE_ARN")
        match = ROLE_ARN_PATTERN.fullmatch(role_arn or "")
        if match is None:
            raise BootstrapError("GitHub AWS_ROLE_ARN is invalid")
        if isolated and (
            github.get("DRAFT_DOMAIN") != domain
            or match.group("partition") != "aws"
            or match.group("account") != account_id
            or match.group("name") != _deployment_role_name(domain, environment)
        ):
            raise BootstrapError("isolated role coordinates do not match the selected draft")
        iam_result = runner.run_json([
            "aws", "iam", "get-role", "--profile", profile,
            "--role-name", match.group("name"), "--output", "json", "--no-cli-pager",
        ])
        if not isinstance(iam_result, dict) or not isinstance(iam_result.get("Role"), dict):
            raise BootstrapError("IAM role evidence is unavailable")
        bindings.append(verify_role_evidence(
            owner=owner,
            domain=domain,
            repo=repo,
            environment=environment,
            account_id=account_id,
            evidence={"github": github, "iam": iam_result["Role"]},
            oidc_subject=oidc_subject,
        ))
    return bindings


class AwsCliS3:
    def __init__(self, *, profile: str, region: str, runner: Optional[CommandRunner] = None):
        self.profile = profile
        self.region = region
        self.runner = runner or CommandRunner()

    def _command(self, operation: str, bucket: str, expected_owner: str) -> list[str]:
        return [
            "aws", "s3api", operation, "--profile", self.profile, "--region", self.region,
            "--bucket", bucket, "--expected-bucket-owner", expected_owner,
        ]

    def bucket_state(self, bucket: str, expected_owner: str) -> dict[str, Any]:
        versioning = self.runner.run_json(self._command("get-bucket-versioning", bucket, expected_owner) + [
            "--output", "json", "--no-cli-pager",
        ])
        ownership = self.runner.run_json(self._command("get-bucket-ownership-controls", bucket, expected_owner) + [
            "--output", "json", "--no-cli-pager",
        ])
        public_access = self.runner.run_json(self._command("get-public-access-block", bucket, expected_owner) + [
            "--output", "json", "--no-cli-pager",
        ])
        rules = ownership.get("OwnershipControls", {}).get("Rules", []) if isinstance(ownership, dict) else []
        block = (
            public_access.get("PublicAccessBlockConfiguration", {})
            if isinstance(public_access, dict)
            else {}
        )
        return {
            "versioning": versioning.get("Status") if isinstance(versioning, dict) and versioning.get("Status") else "null",
            "ownership": rules[0].get("ObjectOwnership") if len(rules) == 1 and isinstance(rules[0], dict) else "unknown",
            "publicAccessBlock": (
                isinstance(block, dict)
                and set(block) == {
                    "BlockPublicAcls",
                    "IgnorePublicAcls",
                    "BlockPublicPolicy",
                    "RestrictPublicBuckets",
                }
                and all(value is True for value in block.values())
            ),
        }

    def head_object(self, bucket: str, key: str, expected_owner: str) -> Optional[dict[str, Any]]:
        result = self.runner.run_json(self._command("head-object", bucket, expected_owner) + [
            "--key", key, "--checksum-mode", "ENABLED", "--output", "json", "--no-cli-pager",
        ], allow_not_found=True)
        if result is None:
            return None
        if not isinstance(result, dict) or not isinstance(result.get("ETag"), str):
            raise BootstrapError("S3 object metadata is invalid")
        return {
            "etag": result["ETag"],
            "versionId": result.get("VersionId") or "null",
            "contentLength": result.get("ContentLength"),
            "contentType": result.get("ContentType"),
            "serverSideEncryption": result.get("ServerSideEncryption"),
            "checksumSHA256": result.get("ChecksumSHA256"),
            "lastModified": result.get("LastModified"),
        }

    def get_object(
        self,
        bucket: str,
        key: str,
        expected_owner: str,
        version_id: Optional[str] = None,
    ) -> bytes:
        handle = tempfile.NamedTemporaryFile(prefix="zoolanding-s3-read-", suffix=".json", delete=False)
        path = Path(handle.name)
        handle.close()
        try:
            command = self._command("get-object", bucket, expected_owner) + ["--key", key]
            if version_id is not None:
                command.extend(["--version-id", version_id])
            command.extend([str(path), "--output", "json", "--no-cli-pager"])
            self.runner.run_json(command)
            return path.read_bytes()
        except OSError as exc:
            raise BootstrapError("S3 object could not be read") from exc
        finally:
            path.unlink(missing_ok=True)

    def put_object(
        self,
        bucket: str,
        key: str,
        body: bytes,
        expected_owner: str,
        *,
        if_match: Optional[str] = None,
        if_none_match: Optional[str] = None,
    ) -> dict[str, str]:
        handle = tempfile.NamedTemporaryFile(prefix="zoolanding-s3-write-", suffix=".json", delete=False)
        path = Path(handle.name)
        try:
            handle.write(body)
            handle.close()
            checksum = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
            command = self._command("put-object", bucket, expected_owner) + [
                "--key", key,
                "--body", str(path),
                "--content-type", "application/json",
                "--server-side-encryption", "AES256",
                "--checksum-algorithm", "SHA256",
                "--checksum-sha256", checksum,
                "--output", "json",
                "--no-cli-pager",
            ]
            if if_match is not None:
                command.extend(["--if-match", if_match])
            if if_none_match is not None:
                command.extend(["--if-none-match", if_none_match])
            result = self.runner.run_json(command)
            if not isinstance(result, dict) or not isinstance(result.get("ETag"), str) or not result.get("VersionId"):
                raise BootstrapError("versioned S3 write did not return ETag and VersionId")
            return {"etag": result["ETag"], "versionId": result["VersionId"]}
        finally:
            try:
                handle.close()
            finally:
                path.unlink(missing_ok=True)


class InMemoryS3(AwsCliS3):
    """Operator-only body transport; metadata retains the existing CLI checks."""

    def __init__(self, *, profile: str, region: str, environment: str = "test", runner=None, client_factory=None):
        super().__init__(profile=profile, region=region, runner=runner)
        if environment not in ENVIRONMENTS:
            raise BootstrapError("isolated S3 environment is invalid")
        self.environment = environment
        try:
            if client_factory is None:
                from boto3 import Session
                from botocore.config import Config

                session = Session(profile_name=profile)
                config = Config(
                    signature_version="s3v4", connect_timeout=10, read_timeout=60,
                    retries={"mode": "standard", "total_max_attempts": 1},
                )

                def client_factory():
                    return session.client("s3", region_name=region, config=config)

            self._client_factory = client_factory
            self.client = client_factory()
        except ImportError:
            raise BootstrapError("isolated onboarding requires operator-only boto3") from None
        except Exception:
            raise BootstrapError("isolated S3 client could not be initialized") from None

    def _parameters(self, bucket, key, expected_owner):
        require_environment_bucket(self.environment, bucket)
        if key not in {SCOPE_KEY, AUTHZ_KEY}:
            raise BootstrapError("isolated S3 key is not allowlisted")
        return {"Bucket": bucket, "Key": key, "ExpectedBucketOwner": expected_owner}

    def bucket_state(self, bucket: str, expected_owner: str) -> dict[str, Any]:
        require_environment_bucket(self.environment, bucket)
        try:
            return super().bucket_state(bucket, expected_owner)
        except BootstrapError as exc:
            raise S3OperationError("bucket_controls", _s3_failure_family(exc)) from None

    def head_object(self, bucket: str, key: str, expected_owner: str) -> Optional[dict[str, Any]]:
        self._parameters(bucket, key, expected_owner)
        operation = "scope_head" if key == SCOPE_KEY else "authz_head"
        try:
            return super().head_object(bucket, key, expected_owner)
        except BootstrapError as exc:
            raise S3OperationError(operation, _s3_failure_family(exc)) from None

    def prior_scope_version(
        self, bucket: str, expected_owner: str, current_head: dict[str, Any]
    ) -> str:
        require_environment_bucket(self.environment, bucket)
        try:
            result = self.client.list_object_versions(
                Bucket=bucket, ExpectedBucketOwner=expected_owner, Prefix=SCOPE_KEY, MaxKeys=2,
            )
        except Exception as exc:
            raise S3OperationError("scope_version_history", _s3_failure_family(exc)) from None
        versions = result.get("Versions") if isinstance(result, dict) else None
        if (
            not isinstance(versions, list) or len(versions) != 2 or result.get("DeleteMarkers")
            or any(not isinstance(item, dict) or item.get("Key") != SCOPE_KEY for item in versions)
        ):
            raise BootstrapError("recovery requires two consecutive scope versions")
        current, prior = versions
        version_id = prior.get("VersionId")
        if (
            current.get("IsLatest") is not True or prior.get("IsLatest") is not False
            or current.get("ETag") != current_head.get("etag")
            or current.get("VersionId") != current_head.get("versionId")
            or not isinstance(version_id, str) or not version_id or version_id == "null"
            or version_id == current.get("VersionId")
        ):
            raise BootstrapError("recovery scope versions changed")
        return version_id

    def get_object(self, bucket, key, expected_owner, version_id=None):
        parameters = self._parameters(bucket, key, expected_owner)
        scope_kind = "scope" if key == SCOPE_KEY else "authz"
        version_kind = "versioned" if version_id is not None else "current"
        operation = f"{scope_kind}_{version_kind}_get"
        if version_id is not None:
            parameters["VersionId"] = version_id
        try:
            stream = self.client.get_object(**parameters)["Body"]
            try:
                body = stream.read()
                if not isinstance(body, bytes):
                    raise S3OperationError(operation, "invalid_response")
                return body
            finally:
                stream.close()
        except S3OperationError:
            raise
        except Exception as exc:
            raise S3OperationError(operation, _s3_failure_family(exc)) from None

    def put_object(self, bucket, key, body, expected_owner, *, if_match=None, if_none_match=None):
        parameters = self._parameters(bucket, key, expected_owner)
        operation = "scope_put" if key == SCOPE_KEY else "authz_put"
        parameters.update(
            Body=body, ContentType="application/json", ServerSideEncryption="AES256",
            ChecksumAlgorithm="SHA256",
            ChecksumSHA256=base64.b64encode(hashlib.sha256(body).digest()).decode("ascii"),
        )
        if if_match is not None:
            parameters["IfMatch"] = if_match
        if if_none_match is not None:
            parameters["IfNoneMatch"] = if_none_match
        try:
            # Each write gets its own HTTP pool while retaining the reviewed session and config.
            writer = self._client_factory()
            try:
                result = writer.put_object(**parameters)
            finally:
                # Cleanup cannot invalidate an acknowledged write or mask its failure.
                with suppress(Exception):
                    writer.close()
        except Exception as exc:
            raise S3OperationError(operation, _s3_failure_family(exc)) from None
        if not isinstance(result, dict) or not isinstance(result.get("ETag"), str) or not result.get("VersionId"):
            raise S3OperationError(operation, "invalid_response")
        return {"etag": result["ETag"], "versionId": result["VersionId"]}


def _require_approved_hash(value: str, body: bytes, label: str) -> str:
    if not isinstance(value, str) or not SHA256_PATTERN.fullmatch(value) or value != sha256_hex(body):
        raise BootstrapError(f"{label} approval hash does not match generated bytes")
    return value


def _verify_readback(
    s3: Any,
    *,
    bucket: str,
    key: str,
    expected_owner: str,
    expected_body: bytes,
    result: dict[str, str],
    allow_missing_checksum: bool = False,
) -> None:
    if s3.get_object(bucket, key, expected_owner) != expected_body:
        raise BootstrapError("current S3 readback does not match generated bytes")
    if s3.get_object(bucket, key, expected_owner, result["versionId"]) != expected_body:
        raise BootstrapError("versioned S3 readback does not match generated bytes")
    head = s3.head_object(bucket, key, expected_owner)
    if not head or head.get("etag") != result["etag"] or head.get("versionId") != result["versionId"]:
        raise BootstrapError("S3 metadata readback does not match the new version")
    _require_exact_object_metadata(
        head, expected_body, allow_missing_checksum=allow_missing_checksum,
    )


def _require_exact_object_metadata(
    head: dict[str, Any], expected_body: bytes, *, allow_missing_checksum: bool = False,
) -> None:
    expected_checksum = base64.b64encode(hashlib.sha256(expected_body).digest()).decode("ascii")
    if (
        head.get("contentLength") != len(expected_body)
        or head.get("contentType") != "application/json"
        or head.get("serverSideEncryption") != "AES256"
        or (
            head.get("checksumSHA256") != expected_checksum
            and not (allow_missing_checksum and head.get("checksumSHA256") is None)
        )
    ):
        raise BootstrapError("S3 object encryption, content type, length, or checksum is not exact")


def _read_stable_versioned_object(
    s3: Any,
    *,
    bucket: str,
    key: str,
    expected_owner: str,
    head: dict[str, Any],
) -> bytes:
    current_body = s3.get_object(bucket, key, expected_owner)
    version_body = s3.get_object(bucket, key, expected_owner, head["versionId"])
    if current_body != version_body or s3.head_object(bucket, key, expected_owner) != head:
        raise BootstrapError("S3 object changed during reviewed readback")
    return current_body


def _require_catalog_grants_preserved(previous: bytes, candidate: bytes) -> None:
    try:
        old_rules = json.loads(previous)
    except (ValueError, UnicodeError):
        # A malformed historical object cannot authorize catalog participation.
        return
    if not isinstance(old_rules, list):
        return
    enrolled = [rule for rule in old_rules if isinstance(rule, dict) and "catalog" in rule]
    if not enrolled:
        return
    try:
        new_rules = json.loads(candidate)
    except (ValueError, UnicodeError):
        raise BootstrapError("reviewed catalog authorization must be preserved") from None
    if not isinstance(new_rules, list):
        raise BootstrapError("reviewed catalog authorization must be preserved")
    for old_rule in enrolled:
        matches = [rule for rule in new_rules if isinstance(rule, dict) and rule.get("roleArn") == old_rule.get("roleArn")]
        if len(matches) != 1 or canonical_json_bytes(matches[0]) != canonical_json_bytes(old_rule):
            raise BootstrapError("reviewed catalog authorization must be preserved")


def apply_private_bundle(
    s3: Any,
    *,
    bucket: str,
    expected_owner: str,
    scope_bytes: bytes,
    authz_bytes: bytes,
    approved_scope_sha256: str,
    approved_authz_sha256: str,
    expected_current_authz_etag: str,
    expected_current_authz_version_id: str,
    expected_current_scope_etag: str,
    expected_current_scope_version_id: str,
    expected_current_scope_sha256: str,
    expected_current_authz_sha256: Optional[str] = None,
    require_scope_unchanged: bool = False,
) -> dict[str, Any]:
    _require_approved_hash(approved_scope_sha256, scope_bytes, "scope registry")
    _require_approved_hash(approved_authz_sha256, authz_bytes, "authorization")
    state = s3.bucket_state(bucket, expected_owner)
    if state.get("versioning") != "Enabled":
        raise BootstrapError("S3 versioning must be enabled before bootstrap")
    if state.get("ownership") != "BucketOwnerEnforced":
        raise BootstrapError("S3 bucket ownership must be BucketOwnerEnforced")
    if state.get("publicAccessBlock") is not True:
        raise BootstrapError("all S3 public access block controls must be enabled")

    current_authz = s3.head_object(bucket, AUTHZ_KEY, expected_owner)
    allow_missing_baseline_checksum = (
        expected_current_authz_sha256 is not None
        and bucket == ENVIRONMENT_BUCKETS["production"]
    )
    previous_authz: Optional[dict[str, str]] = None
    if current_authz is None:
        if (
            expected_current_authz_etag != "MISSING"
            or expected_current_authz_version_id != "MISSING"
        ):
            raise BootstrapError("authorization object presence changed after review")
    else:
        if (
            current_authz.get("etag") != expected_current_authz_etag
            or current_authz.get("versionId") != expected_current_authz_version_id
        ):
            raise BootstrapError("authorization object changed after review")
        try:
            enrollment_baseline = _read_stable_versioned_object(
                s3, bucket=bucket, key=AUTHZ_KEY, expected_owner=expected_owner, head=current_authz,
            )
        except BootstrapError:
            raise
        except Exception:
            raise BootstrapError("authorization baseline could not be verified") from None
        _require_catalog_grants_preserved(enrollment_baseline, authz_bytes)
    scope_head = s3.head_object(bucket, SCOPE_KEY, expected_owner)
    if require_scope_unchanged and (
        bucket not in ENVIRONMENT_BUCKETS.values() or scope_head is None
        or current_authz is None or expected_current_authz_sha256 is None
    ):
        raise BootstrapError("recovery requires the reviewed scope and authorization objects")
    if expected_current_authz_sha256 is not None:
        if bucket not in ENVIRONMENT_BUCKETS.values():
            raise BootstrapError("isolated S3 bucket is not allowlisted")
        if current_authz is None or scope_head is None:
            raise BootstrapError("isolated onboarding requires both existing private objects")
        current_authz_body = _read_stable_versioned_object(
            s3, bucket=bucket, key=AUTHZ_KEY, expected_owner=expected_owner, head=current_authz,
        )
        _require_approved_hash(expected_current_authz_sha256, current_authz_body, "current authorization")
        _require_exact_object_metadata(
            current_authz, current_authz_body,
            allow_missing_checksum=allow_missing_baseline_checksum,
        )
    scope_result: dict[str, str]
    scope_written = False
    previous_scope: Optional[dict[str, str]] = None
    if scope_head is None:
        if (
            expected_current_scope_etag != "MISSING"
            or expected_current_scope_version_id != "MISSING"
            or expected_current_scope_sha256 != "MISSING"
        ):
            raise BootstrapError("scope registry presence changed after review")
        scope_result = s3.put_object(
            bucket, SCOPE_KEY, scope_bytes, expected_owner, if_none_match="*"
        )
        scope_written = True
        _verify_readback(
            s3,
            bucket=bucket,
            key=SCOPE_KEY,
            expected_owner=expected_owner,
            expected_body=scope_bytes,
            result=scope_result,
        )
    else:
        if (
            scope_head.get("etag") != expected_current_scope_etag
            or scope_head.get("versionId") != expected_current_scope_version_id
        ):
            raise BootstrapError("scope registry metadata changed after review")
        current_scope_body = _read_stable_versioned_object(
            s3,
            bucket=bucket,
            key=SCOPE_KEY,
            expected_owner=expected_owner,
            head=scope_head,
        )
        _require_approved_hash(
            expected_current_scope_sha256,
            current_scope_body,
            "current scope registry",
        )
        _require_exact_object_metadata(
            scope_head, current_scope_body,
            allow_missing_checksum=allow_missing_baseline_checksum and not require_scope_unchanged,
        )
        if require_scope_unchanged and current_scope_body != scope_bytes:
            raise BootstrapError("recovery requires the reviewed scope bytes to stay unchanged")
        previous_scope = {
            "etag": scope_head["etag"],
            "versionId": scope_head["versionId"],
            "sha256": sha256_hex(current_scope_body),
        }
        if current_scope_body == scope_bytes:
            scope_result = {
                "etag": scope_head["etag"],
                "versionId": scope_head["versionId"],
            }
        else:
            validate_append_only_scope_update(current_scope_body, scope_bytes)
            scope_result = s3.put_object(
                bucket,
                SCOPE_KEY,
                scope_bytes,
                expected_owner,
                if_match=expected_current_scope_etag,
            )
            scope_written = True
            _verify_readback(
                s3,
                bucket=bucket,
                key=SCOPE_KEY,
                expected_owner=expected_owner,
                expected_body=scope_bytes,
                result=scope_result,
            )

    if current_authz is not None:
        previous_authz_body = _read_stable_versioned_object(
            s3,
            bucket=bucket,
            key=AUTHZ_KEY,
            expected_owner=expected_owner,
            head=current_authz,
        )
        previous_authz = {
            "etag": expected_current_authz_etag,
            "versionId": expected_current_authz_version_id,
            "sha256": sha256_hex(previous_authz_body),
        }
    if expected_current_authz_sha256 is not None:
        _require_approved_hash(expected_current_authz_sha256, previous_authz_body, "current authorization")
        _require_exact_object_metadata(
            current_authz, previous_authz_body,
            allow_missing_checksum=allow_missing_baseline_checksum,
        )
        _verify_readback(
            s3, bucket=bucket, key=SCOPE_KEY, expected_owner=expected_owner,
            expected_body=scope_bytes, result=scope_result,
        )
        if s3.bucket_state(bucket, expected_owner) != state:
            raise BootstrapError("private bucket controls changed before authorization write")
    if require_scope_unchanged and s3.head_object(bucket, AUTHZ_KEY, expected_owner) != current_authz:
        raise BootstrapError("authorization changed immediately before recovery write")
    authz_result = s3.put_object(
        bucket,
        AUTHZ_KEY,
        authz_bytes,
        expected_owner,
        if_match=(expected_current_authz_etag if current_authz is not None else None),
        if_none_match=("*" if current_authz is None else None),
    )
    _verify_readback(
        s3,
        bucket=bucket,
        key=AUTHZ_KEY,
        expected_owner=expected_owner,
        expected_body=authz_bytes,
        result=authz_result,
    )
    _verify_readback(
        s3,
        bucket=bucket,
        key=SCOPE_KEY,
        expected_owner=expected_owner,
        expected_body=scope_bytes,
        result=scope_result,
    )
    return {
        "bucket": bucket,
        "scope": {**scope_result, "sha256": sha256_hex(scope_bytes), "written": scope_written},
        "authz": {**authz_result, "sha256": sha256_hex(authz_bytes), "written": True},
        "previousScope": previous_scope,
        "previousAuthz": previous_authz,
    }


def rollback_object(
    s3: Any,
    *,
    bucket: str,
    key: str,
    expected_owner: str,
    restore_version_id: str,
    approved_restore_sha256: str,
    expected_current_etag: str,
    canonical_scope_bytes: bytes,
    environment: str,
) -> dict[str, str]:
    if key not in {AUTHZ_KEY, SCOPE_KEY}:
        raise BootstrapError("rollback key is not allowlisted")
    state = s3.bucket_state(bucket, expected_owner)
    if (
        state.get("versioning") != "Enabled"
        or state.get("ownership") != "BucketOwnerEnforced"
        or state.get("publicAccessBlock") is not True
    ):
        raise BootstrapError("rollback requires versioning, private access, and enforced bucket ownership")
    current = s3.head_object(bucket, key, expected_owner)
    if not current or current.get("etag") != expected_current_etag:
        raise BootstrapError("rollback target changed after review")
    restore_body = s3.get_object(bucket, key, expected_owner, restore_version_id)
    _require_approved_hash(approved_restore_sha256, restore_body, "rollback version")
    validate_restore_contract(
        key=key,
        restore_body=restore_body,
        canonical_scope_bytes=canonical_scope_bytes,
        environment=environment,
        expected_owner=expected_owner,
    )
    result = s3.put_object(
        bucket, key, restore_body, expected_owner, if_match=expected_current_etag
    )
    _verify_readback(
        s3,
        bucket=bucket,
        key=key,
        expected_owner=expected_owner,
        expected_body=restore_body,
        result=result,
    )
    return {**result, "sha256": sha256_hex(restore_body)}


def _parse_canonical_json_bytes(body: bytes, label: str) -> Any:
    if not isinstance(body, bytes) or not body:
        raise BootstrapError(f"{label} is unavailable")
    try:
        value = json.loads(
            body.decode("utf-8"),
            parse_constant=lambda item: (_ for _ in ()).throw(ValueError(item)),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise BootstrapError(f"{label} is invalid JSON") from exc
    if canonical_json_bytes(value) != body:
        raise BootstrapError(f"{label} is not canonical JSON")
    return value


def _validated_scope_contract(canonical_scope_bytes: bytes) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    contract = _parse_canonical_json_bytes(canonical_scope_bytes, "canonical scope contract")
    if (
        not isinstance(contract, dict)
        or set(contract) != {"version", "scopes"}
        or type(contract.get("version")) is not int
        or contract["version"] != 1
        or not isinstance(contract.get("scopes"), list)
        or not contract["scopes"]
    ):
        raise BootstrapError("canonical scope contract shape is invalid")

    scopes_by_domain: dict[str, dict[str, str]] = {}
    repos: set[str] = set()
    draft_ids: set[str] = set()
    for scope in contract["scopes"]:
        if not isinstance(scope, dict) or set(scope) != {"domain", "repo", "tenantId", "draftId"}:
            raise BootstrapError("canonical scope entry shape is invalid")
        domain = _strict_domain(scope.get("domain"))
        repo = _strict_repo(scope.get("repo"))
        tenant_id = _strict_id(scope.get("tenantId"), "tenantId")
        draft_id = _strict_id(scope.get("draftId"), "draftId")
        if domain in scopes_by_domain or repo in repos or draft_id in draft_ids:
            raise BootstrapError("canonical scope entry is duplicated")
        scopes_by_domain[domain] = {
            "domain": domain,
            "repo": repo,
            "tenantId": tenant_id,
            "draftId": draft_id,
        }
        repos.add(repo)
        draft_ids.add(draft_id)
    if list(scopes_by_domain) != sorted(scopes_by_domain):
        raise BootstrapError("canonical scope entries are not sorted")
    return contract, scopes_by_domain


def validate_append_only_scope_update(current_scope_bytes: bytes, proposed_scope_bytes: bytes) -> None:
    _, current_by_domain = _validated_scope_contract(current_scope_bytes)
    _, proposed_by_domain = _validated_scope_contract(proposed_scope_bytes)
    if not set(current_by_domain) < set(proposed_by_domain):
        raise BootstrapError("scope registry update must append at least one new canonical draft")
    if any(
        proposed_by_domain.get(domain) != scope
        for domain, scope in current_by_domain.items()
    ):
        raise BootstrapError("existing scope mappings are immutable during append")


def validate_restore_contract(
    *,
    key: str,
    restore_body: bytes,
    canonical_scope_bytes: bytes,
    environment: str,
    expected_owner: str,
) -> None:
    if key not in {AUTHZ_KEY, SCOPE_KEY}:
        raise BootstrapError("rollback key is not allowlisted")
    if environment not in ENVIRONMENTS or not re.fullmatch(r"\d{12}", expected_owner):
        raise BootstrapError("rollback environment or AWS account is invalid")
    _, scopes_by_domain = _validated_scope_contract(canonical_scope_bytes)
    if key == SCOPE_KEY:
        if restore_body != canonical_scope_bytes:
            raise BootstrapError("scope rollback would change the stable canonical registry")
        return

    rules = _parse_canonical_json_bytes(restore_body, "authorization rollback version")
    if not isinstance(rules, list) or len(rules) != len(scopes_by_domain):
        raise BootstrapError("authorization rollback rule count is invalid")
    seen_domains: set[str] = set()
    seen_role_arns: set[str] = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {
            "roleArn", "tenantId", "draftId", "domains", "environments", "actions"
        }:
            raise BootstrapError("authorization rollback rule shape is invalid")
        domains = rule.get("domains")
        if not isinstance(domains, list) or len(domains) != 1:
            raise BootstrapError("authorization rollback domain scope is invalid")
        domain = _strict_domain(domains[0])
        scope = scopes_by_domain.get(domain)
        if scope is None or domain in seen_domains:
            raise BootstrapError("authorization rollback domain is unregistered or duplicated")
        role_arn = rule.get("roleArn")
        match = ROLE_ARN_PATTERN.fullmatch(role_arn) if isinstance(role_arn, str) else None
        if (
            match is None
            or match.group("partition") != "aws"
            or match.group("account") != expected_owner
            or match.group("name") != _deployment_role_name(domain, environment)
            or role_arn in seen_role_arns
            or rule.get("tenantId") != scope["tenantId"]
            or rule.get("draftId") != scope["draftId"]
            or rule.get("environments") != [environment]
            or rule.get("actions") != list(CANONICAL_ACTIONS)
        ):
            raise BootstrapError("authorization rollback binding is not exact")
        seen_domains.add(domain)
        seen_role_arns.add(role_arn)
    if seen_domains != set(scopes_by_domain):
        raise BootstrapError("authorization rollback is missing canonical scopes")


def build_isolated_bundle(
    *,
    scope_bytes: bytes,
    authz_bytes: bytes,
    target_scope: dict[str, str],
    target_binding: dict[str, str],
    expected_owner: str,
    environment: str,
) -> tuple[bytes, bytes, str]:
    if environment not in ENVIRONMENTS:
        raise BootstrapError("environment must be test or production")
    if environment == "production" and not _is_reviewed_production_pair(
        target_scope.get("domain"), target_scope.get("repo"),
    ):
        raise BootstrapError("isolated production onboarding is limited to the reviewed target")
    contract, existing = _validated_scope_contract(scope_bytes)
    validate_restore_contract(
        key=AUTHZ_KEY, restore_body=authz_bytes, canonical_scope_bytes=scope_bytes,
        environment=environment, expected_owner=expected_owner,
    )
    rules = _parse_canonical_json_bytes(authz_bytes, "current authorization")
    selected = {"version": 1, "scopes": [target_scope]}
    selected_bytes = canonical_json_bytes(selected)
    _validated_scope_contract(selected_bytes)
    if target_scope["tenantId"] != target_scope["repo"] or target_scope["draftId"] != target_scope["repo"]:
        raise BootstrapError("isolated onboarding requires repository-derived IDs")
    target_rule = build_authz_rules(selected, [target_binding], environment)[0]
    validate_restore_contract(
        key=AUTHZ_KEY, restore_body=canonical_json_bytes([target_rule]),
        canonical_scope_bytes=selected_bytes, environment=environment, expected_owner=expected_owner,
    )
    domain = target_scope["domain"]
    identities = {target_scope[key] for key in ("repo", "tenantId", "draftId")}
    for old in contract["scopes"]:
        if old["domain"] != domain and identities.intersection(old[key] for key in ("repo", "tenantId", "draftId")):
            raise BootstrapError("isolated identity collides with an existing scope")
    if domain in existing:
        matched = [rule for rule in rules if rule["domains"] == [domain]]
        if existing[domain] != target_scope or matched != [target_rule]:
            raise BootstrapError("isolated target conflicts with its existing scope or grant")
        return scope_bytes, authz_bytes, "noop"
    if any(rule["roleArn"] == target_rule["roleArn"] for rule in rules):
        raise BootstrapError("isolated role collides with an existing grant")
    scopes = list(contract["scopes"])
    index = next((i for i, old in enumerate(scopes) if old["domain"] > domain), len(scopes))
    scopes.insert(index, target_scope)
    proposed_scope = canonical_json_bytes({"version": 1, "scopes": scopes})
    proposed_authz = canonical_json_bytes(rules + [target_rule])
    validate_append_only_scope_update(scope_bytes, proposed_scope)
    validate_restore_contract(
        key=AUTHZ_KEY, restore_body=proposed_authz, canonical_scope_bytes=proposed_scope,
        environment=environment, expected_owner=expected_owner,
    )
    return proposed_scope, proposed_authz, "add"


# A deliberate 2026-11-19 withdrawal left a reservation in TEST. Its identity
# stays private. Pin both complete input and output objects as a pair, so no
# other inventory or missing grant can enter this single onboarding path.
WORKSHOP_DOMAIN = "taller-piloto.zoolandingpage.com.mx"
WORKSHOP_REPO = "draft-taller-piloto-zoolandingpage-com-mx"
WORKSHOP_BEFORE = "9b8aef83919544091bdddced3a34e7f6aecb25df1e4e067c98303270c748b61f"
WORKSHOP_AFTER = "055c8602dbe08ba9820ad612737cb47d6ae0738dc64df2b727d0571a875bbe76"


def _workshop_pair(scope_bytes: bytes, authz_bytes: bytes) -> str:
    return sha256_hex((sha256_hex(scope_bytes) + ":" + sha256_hex(authz_bytes)).encode("ascii"))


def build_workshop_bundle(
    *, registry: dict[str, Any], scope_bytes: bytes, authz_bytes: bytes,
    target_scope: dict[str, str], target_binding: dict[str, str],
    expected_owner: str, environment: str,
) -> tuple[bytes, bytes, str]:
    """Add only the test workshop while keeping the withdrawn scope reserved."""
    entries = [x for x in registry["drafts"] if x.get("domain") == WORKSHOP_DOMAIN]
    if (
        environment != "test" or _registry_version(registry) != 2
        or len(entries) != 1 or entries[0].get("repo") != WORKSHOP_REPO
        or entries[0].get("deploymentEnvironments") != ["test"]
        or _registered_repo_owner(registry, WORKSHOP_REPO) != "LynxPardelle"
        or target_scope != dict(domain=WORKSHOP_DOMAIN, repo=WORKSHOP_REPO,
                                tenantId=WORKSHOP_REPO, draftId=WORKSHOP_REPO)
    ):
        raise BootstrapError("workshop requires the reviewed test-only repository")
    pair = _workshop_pair(scope_bytes, authz_bytes)
    if pair not in (WORKSHOP_BEFORE, WORKSHOP_AFTER):
        raise BootstrapError("workshop private baseline changed; review required")
    contract, by_domain = _validated_scope_contract(scope_bytes)
    rules = _parse_canonical_json_bytes(authz_bytes, "workshop authorization")
    if not isinstance(rules, list) or any(
        not isinstance(rule, dict) or not isinstance(rule.get("domains"), list)
        or len(rule["domains"]) != 1 for rule in rules
    ):
        raise BootstrapError("invalid workshop baseline rules")
    active = {_strict_domain(rule["domains"][0]) for rule in rules}
    reserved = set(by_domain) - active
    if (
        len(reserved) != 1 or len(active) != len(rules) or active - set(by_domain)
        or WORKSHOP_DOMAIN in reserved or reserved.intersection(x["domain"] for x in registry["drafts"])
        or (WORKSHOP_DOMAIN in active) != (pair == WORKSHOP_AFTER)
    ):
        raise BootstrapError("unexpected workshop reservation or grant")
    withdrawn = by_domain[next(iter(reserved))]
    reserved_ids = {withdrawn[key] for key in ("repo", "tenantId", "draftId")}
    if reserved_ids.intersection(entry["repo"] for entry in registry["drafts"]):
        raise BootstrapError("workshop would reuse a withdrawn identity")

    # Project only for the strict bijection check. The append-only input never
    # loses the reserved scope, even transiently on disk or in the write plan.
    def active_bytes(scopes):
        return canonical_json_bytes({"version": 1, "scopes": [
            item for item in scopes if item["domain"] not in reserved
        ]})

    checked, proposed_authz, mode = build_isolated_bundle(
        scope_bytes=active_bytes(contract["scopes"]), authz_bytes=authz_bytes,
        target_scope=target_scope, target_binding=target_binding,
        expected_owner=expected_owner, environment="test",
    )
    if mode == "noop" and pair == WORKSHOP_AFTER:
        return scope_bytes, authz_bytes, "noop"
    if mode != "add" or pair != WORKSHOP_BEFORE:
        raise BootstrapError("workshop operation changed")
    scopes = sorted([*contract["scopes"], target_scope], key=lambda row: row["domain"])
    proposed_scope = canonical_json_bytes({"version": 1, "scopes": scopes})
    validate_append_only_scope_update(scope_bytes, proposed_scope)
    if checked != active_bytes(scopes) or _workshop_pair(proposed_scope, proposed_authz) != WORKSHOP_AFTER:
        raise BootstrapError("workshop candidate differs from the reviewed pair")
    return proposed_scope, proposed_authz, "add"


def build_recovery_bundle(
    *,
    incident: str,
    prior_scope_bytes: bytes,
    current_scope_bytes: bytes,
    current_authz_bytes: bytes,
    target_scope: dict[str, str],
    target_binding: dict[str, str],
    expected_owner: str,
    environment: str,
) -> tuple[bytes, bytes, str]:
    reviewed = RECOVERY_INCIDENTS.get(incident)
    domain = target_scope.get("domain")
    if (
        reviewed is None or (environment, domain) != reviewed[:2]
        or target_scope.get("repo") != LYNX_OFFER_REPOS[reviewed[1]]
    ):
        raise BootstrapError("recovery does not match the reviewed incident")
    proposed_scope, proposed_authz, mode = build_isolated_bundle(
        scope_bytes=prior_scope_bytes, authz_bytes=current_authz_bytes,
        target_scope=target_scope, target_binding=target_binding,
        expected_owner=expected_owner, environment=environment,
    )
    if mode != "add" or proposed_scope != current_scope_bytes:
        raise BootstrapError("recovery requires the exact interrupted scope addition")
    # The candidate builder proves one rule per canonical scope and exactly one addition.
    if len(json.loads(proposed_authz)) != reviewed[2]:
        raise BootstrapError("recovery requires the observed scope count")
    return current_scope_bytes, proposed_authz, "recover-authz"


def _parse_overrides(values: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise BootstrapError("tenant override must use domain=tenantId")
        domain, tenant_id = value.split("=", 1)
        domain = _strict_domain(domain)
        if domain in overrides:
            raise BootstrapError("tenant override is duplicated")
        overrides[domain] = _strict_id(tenant_id, "tenantId")
    return overrides


def _account_id(runner: CommandRunner, profile: str) -> str:
    result = runner.run_json([
        "aws", "sts", "get-caller-identity", "--profile", profile,
        "--output", "json", "--no-cli-pager",
    ])
    account_id = result.get("Account") if isinstance(result, dict) else None
    if not isinstance(account_id, str) or not re.fullmatch(r"\d{12}", account_id):
        raise BootstrapError("AWS account identity is unavailable")
    return account_id


def _generated_bundle(args: argparse.Namespace, environment: str, runner: CommandRunner) -> tuple[bytes, bytes, str]:
    registry = _load_json_file(args.registry)
    overrides = _parse_overrides(args.tenant_override)
    scopes = build_scope_registry(
        registry,
        expected_draft_count=args.expected_draft_count,
        tenant_overrides=overrides,
        environment=environment,
    )
    account_id = _account_id(runner, args.profile)
    bindings = collect_verified_bindings(
        registry,
        environment=environment,
        profile=args.profile,
        account_id=account_id,
        runner=runner,
    )
    rules = build_authz_rules(scopes, bindings, environment)
    return canonical_json_bytes(scopes), canonical_json_bytes(rules), account_id


def _central_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BootstrapError("S3 object timestamp is invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BootstrapError("S3 object timestamp is invalid") from exc
    if parsed.tzinfo is None:
        raise BootstrapError("S3 object timestamp has no timezone")
    return parsed.astimezone(CENTRAL_TIME).isoformat()


def _safe_head(head: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if head is None:
        return None
    return {
        "etag": head.get("etag"),
        "versionId": head.get("versionId"),
        "contentLength": head.get("contentLength"),
        "lastModifiedCentral": _central_timestamp(head.get("lastModified")),
    }


def _read_live_test_private_bundle(
    s3: Any,
    *,
    expected_owner: str,
) -> tuple[dict[str, Any], dict[str, bytes]]:
    bucket = ENVIRONMENT_BUCKETS["test"]
    state = s3.bucket_state(bucket, expected_owner)
    if state != {
        "versioning": "Enabled",
        "ownership": "BucketOwnerEnforced",
        "publicAccessBlock": True,
    }:
        raise BootstrapError("test evidence requires a private versioned bucket")
    snapshots: dict[str, bytes] = {}
    for label, key in (("scope", SCOPE_KEY), ("authz", AUTHZ_KEY)):
        head = s3.head_object(bucket, key, expected_owner)
        if head is None:
            raise BootstrapError("test evidence requires the live private bundle")
        body = _read_stable_versioned_object(
            s3, bucket=bucket, key=key, expected_owner=expected_owner, head=head,
        )
        _require_exact_object_metadata(head, body)
        snapshots[label] = body
    validate_restore_contract(
        key=AUTHZ_KEY,
        restore_body=snapshots["authz"],
        canonical_scope_bytes=snapshots["scope"],
        environment="test",
        expected_owner=expected_owner,
    )
    return state, snapshots


def _isolated_command(args: argparse.Namespace, *, write: bool) -> dict[str, Any]:
    domain = _strict_domain(args.add_domain)
    environment = args.environment
    bucket = args.bucket if write else (
        args.test_bucket if environment == "test" else args.production_bucket
    )
    incident = getattr(args, "recovery", None)
    recovery = incident is not None
    if recovery and (environment, domain) != RECOVERY_INCIDENTS.get(incident, ())[:2]:
        raise BootstrapError("recovery does not match the reviewed incident")
    if args.tenant_override:
        raise BootstrapError("isolated onboarding does not accept tenant overrides")
    if environment == "production" and domain not in ISOLATED_PRODUCTION_REPOS:
        raise BootstrapError("isolated production onboarding is limited to the reviewed domain")
    require_environment_bucket(environment, bucket)
    registry = _load_json_file(args.registry, reject_duplicate_keys=True)
    reviewed_scopes = build_scope_registry(
        registry, expected_draft_count=args.expected_draft_count,
        tenant_overrides={}, environment=environment,
    )
    selected = [scope for scope in reviewed_scopes["scopes"] if scope["domain"] == domain]
    if len(selected) != 1:
        raise BootstrapError("isolated domain must select exactly one registered draft")
    _require_isolated_repository(registry, domain, selected[0]["repo"], environment)
    runner = CommandRunner()
    account = _account_id(runner, args.profile)
    bindings = collect_verified_bindings(
        registry, environment=environment, profile=args.profile, account_id=account,
        runner=runner, domain=domain,
    )
    s3 = InMemoryS3(
        profile=args.profile, region=args.region, environment=environment, runner=runner,
    )
    state = s3.bucket_state(bucket, account)
    if state != {"versioning": "Enabled", "ownership": "BucketOwnerEnforced", "publicAccessBlock": True}:
        raise BootstrapError("isolated onboarding requires a private versioned bucket")
    snapshots = {}
    for label, key in (("scope", SCOPE_KEY), ("authz", AUTHZ_KEY)):
        head = s3.head_object(bucket, key, account)
        if head is None:
            raise BootstrapError("isolated onboarding requires both existing private objects")
        body = _read_stable_versioned_object(s3, bucket=bucket, key=key, expected_owner=account, head=head)
        _require_exact_object_metadata(
            head, body,
            allow_missing_checksum=(environment == "production" and (not recovery or label == "authz")),
        )
        snapshots[label] = (head, body)
    recovery_prior = None
    if recovery:
        current_scope_head, current_scope = snapshots["scope"]
        previous_version = s3.prior_scope_version(bucket, account, current_scope_head)
        previous_scope = s3.get_object(bucket, SCOPE_KEY, account, previous_version)
        if write:
            if previous_version != args.expected_prior_scope_version_id:
                raise BootstrapError("recovery prior scope version changed after review")
            _require_approved_hash(args.expected_prior_scope_sha256, previous_scope, "prior scope")
        scope_bytes, authz_bytes, mode = build_recovery_bundle(
            incident=incident, prior_scope_bytes=previous_scope, current_scope_bytes=current_scope,
            current_authz_bytes=snapshots["authz"][1], target_scope=selected[0],
            target_binding=bindings[0], expected_owner=account, environment=environment,
        )
        recovery_prior = {"versionId": previous_version, "sha256": sha256_hex(previous_scope)}
    elif domain == WORKSHOP_DOMAIN:
        scope_bytes, authz_bytes, mode = build_workshop_bundle(
            registry=registry, scope_bytes=snapshots["scope"][1], authz_bytes=snapshots["authz"][1],
            target_scope=selected[0], target_binding=bindings[0], expected_owner=account,
            environment=environment,
        )
    else:
        scope_bytes, authz_bytes, mode = build_isolated_bundle(
            scope_bytes=snapshots["scope"][1], authz_bytes=snapshots["authz"][1],
            target_scope=selected[0], target_binding=bindings[0], expected_owner=account,
            environment=environment,
        )
    response = {
        "mode": "apply" if write else "plan", "environment": environment, "domain": domain,
        "repo": selected[0]["repo"], "updateMode": mode, "bucketState": state,
        "scopeCount": len(json.loads(scope_bytes)["scopes"]), "ruleCount": len(json.loads(authz_bytes)),
        "scopeSha256": sha256_hex(scope_bytes), "authzSha256": sha256_hex(authz_bytes),
        "existingScopesPreserved": True, "existingGrantsPreserved": True,
    }
    if recovery_prior is not None:
        response["priorScope"] = recovery_prior
    if write:
        _require_approved_hash(args.approve_scope_sha256, scope_bytes, "scope registry")
        _require_approved_hash(args.approve_authz_sha256, authz_bytes, "authorization")
    for label, key in (("scope", SCOPE_KEY), ("authz", AUTHZ_KEY)):
        head, body = snapshots[label]
        if write:
            if (
                head["etag"] != getattr(args, f"expected_current_{label}_etag")
                or head["versionId"] != getattr(args, f"expected_current_{label}_version_id")
            ):
                raise BootstrapError("isolated baseline metadata changed after review")
            _require_approved_hash(getattr(args, f"expected_current_{label}_sha256"), body, "current private object")
        _verify_readback(
            s3, bucket=bucket, key=key, expected_owner=account,
            expected_body=body, result=head,
            allow_missing_checksum=(environment == "production"),
        )
        response[f"current{label.title()}"] = _safe_head(head)
        response[f"current{label.title()}Sha256"] = sha256_hex(body)
    if s3.bucket_state(bucket, account) != state:
        raise BootstrapError("private bucket controls changed after review")
    if not write:
        return response
    test_evidence_sha256: Optional[str] = None
    if environment == "production":
        if args.canary_repo != selected[0]["repo"]:
            raise BootstrapError("production canary must be the reviewed isolated repository")
        test_s3 = InMemoryS3(
            profile=args.profile, region=args.region, environment="test", runner=runner,
        )
        test_state, test_snapshots = _read_live_test_private_bundle(
            test_s3, expected_owner=account,
        )
        if test_state != state:
            raise BootstrapError("production append requires the same private TEST bucket controls")
        _, test_scopes = _validated_scope_contract(test_snapshots["scope"])
        if test_scopes.get(domain) != selected[0]:
            raise BootstrapError("production target is not the exact live TEST scope")
        require_production_scope_subset(test_snapshots["scope"], scope_bytes)
        registry_owner = _strict_owner(registry.get("owner"))
        evidence = collect_test_green_evidence(
            runner=runner, s3=test_s3, owner=registry_owner, account_id=account,
            profile=args.profile, region=args.region, test_commit=args.test_commit,
            test_run_id=args.test_run_id, canary_repo=args.canary_repo,
            canary_run_id=args.canary_run_id,
            expected_scope_bytes=test_snapshots["scope"],
            expected_authz_bytes=test_snapshots["authz"],
            canary_owner=_registered_repo_owner(registry, args.canary_repo),
        )
        require_approved_test_evidence(evidence, args.approve_test_evidence_sha256)
        test_evidence_sha256 = sha256_hex(canonical_json_bytes(evidence))
    if mode == "noop":
        result = {**response, "scopeWritten": False, "authzWritten": False}
        if test_evidence_sha256 is not None:
            result["testEvidenceSha256"] = test_evidence_sha256
        return result
    result = apply_private_bundle(
        s3, bucket=bucket, expected_owner=account, scope_bytes=scope_bytes, authz_bytes=authz_bytes,
        approved_scope_sha256=args.approve_scope_sha256, approved_authz_sha256=args.approve_authz_sha256,
        expected_current_scope_etag=args.expected_current_scope_etag,
        expected_current_scope_version_id=args.expected_current_scope_version_id,
        expected_current_scope_sha256=args.expected_current_scope_sha256,
        expected_current_authz_etag=args.expected_current_authz_etag,
        expected_current_authz_version_id=args.expected_current_authz_version_id,
        expected_current_authz_sha256=args.expected_current_authz_sha256,
        require_scope_unchanged=recovery,
    )
    response = {**response, **result, "authzWritten": True}
    if recovery:
        if result["scope"] != {
            "etag": args.expected_current_scope_etag,
            "versionId": args.expected_current_scope_version_id,
            "sha256": args.expected_current_scope_sha256,
            "written": False,
        }:
            raise BootstrapError("recovery did not preserve the reviewed scope version")
        response["scopeWritten"] = False
    if test_evidence_sha256 is not None:
        response["testEvidenceSha256"] = test_evidence_sha256
    return response


def _plan(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "add_domain", None) is not None:
        return _isolated_command(args, write=False)
    require_environment_bucket("test", args.test_bucket)
    require_environment_bucket("production", args.production_bucket)
    runner = CommandRunner()
    bundles: dict[str, tuple[bytes, bytes, str]] = {}
    environments: dict[str, Any] = {}
    for environment in ENVIRONMENTS:
        scope_bytes, authz_bytes, account_id = _generated_bundle(args, environment, runner)
        bundles[environment] = (scope_bytes, authz_bytes, account_id)
        bucket = args.test_bucket if environment == "test" else args.production_bucket
        s3 = AwsCliS3(profile=args.profile, region=args.region, runner=runner)
        current_authz = s3.head_object(bucket, AUTHZ_KEY, account_id)
        current_scope = s3.head_object(bucket, SCOPE_KEY, account_id)
        current_authz_sha256: Optional[str] = None
        if current_authz is not None:
            current_authz_body = _read_stable_versioned_object(
                s3,
                bucket=bucket,
                key=AUTHZ_KEY,
                expected_owner=account_id,
                head=current_authz,
            )
            _require_exact_object_metadata(current_authz, current_authz_body)
            current_authz_sha256 = sha256_hex(current_authz_body)
        current_scope_sha256: Optional[str] = None
        scope_update_mode = "create"
        if current_scope is not None:
            current_scope_body = _read_stable_versioned_object(
                s3,
                bucket=bucket,
                key=SCOPE_KEY,
                expected_owner=account_id,
                head=current_scope,
            )
            _require_exact_object_metadata(current_scope, current_scope_body)
            current_scope_sha256 = sha256_hex(current_scope_body)
            if current_scope_body == scope_bytes:
                scope_update_mode = "idempotent"
            else:
                validate_append_only_scope_update(current_scope_body, scope_bytes)
                scope_update_mode = "append"
        environments[environment] = {
            "bucket": bucket,
            "bucketState": s3.bucket_state(bucket, account_id),
            "scopeCount": len(json.loads(scope_bytes)["scopes"]),
            "ruleCount": len(json.loads(authz_bytes)),
            "scopeSha256": sha256_hex(scope_bytes),
            "authzSha256": sha256_hex(authz_bytes),
            "currentScope": _safe_head(current_scope),
            "currentScopeSha256": current_scope_sha256,
            "scopeUpdateMode": scope_update_mode,
            "currentAuthz": _safe_head(current_authz),
            "currentAuthzSha256": current_authz_sha256,
        }
    require_production_scope_subset(bundles["test"][0], bundles["production"][0])
    return {
        "mode": "plan",
        "productionScopesSubsetOfTest": True,
        "scopeBytesStableAcrossEnvironments": bundles["test"][0] == bundles["production"][0],
        "environments": environments,
    }


def _apply(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "add_domain", None) is not None:
        return _isolated_command(args, write=True)
    require_environment_bucket(args.environment, args.bucket)
    runner = CommandRunner()
    scope_bytes, authz_bytes, account_id = _generated_bundle(args, args.environment, runner)
    test_evidence_sha256: Optional[str] = None
    if args.environment == "production":
        if (
            args.test_commit is None
            or args.test_run_id is None
            or args.canary_repo is None
            or args.canary_run_id is None
            or args.approve_test_evidence_sha256 is None
        ):
            raise BootstrapError("production apply requires approved machine-readable test evidence")
        test_scope_bytes, test_authz_bytes, test_account_id = _generated_bundle(args, "test", runner)
        if test_account_id != account_id:
            raise BootstrapError("test and production AWS accounts differ")
        require_production_scope_subset(test_scope_bytes, scope_bytes)
        registry = _load_json_file(args.registry)
        owner = _strict_owner(registry.get("owner") if isinstance(registry, dict) else None)
        canary_owner = _registered_repo_owner(registry, args.canary_repo)
        test_s3 = AwsCliS3(profile=args.profile, region=args.region, runner=runner)
        evidence = collect_test_green_evidence(
            runner=runner,
            s3=test_s3,
            owner=owner,
            account_id=account_id,
            profile=args.profile,
            region=args.region,
            test_commit=args.test_commit,
            test_run_id=args.test_run_id,
            canary_repo=args.canary_repo,
            canary_run_id=args.canary_run_id,
            expected_scope_bytes=test_scope_bytes,
            expected_authz_bytes=test_authz_bytes,
            canary_owner=canary_owner,
        )
        require_approved_test_evidence(evidence, args.approve_test_evidence_sha256)
        test_evidence_sha256 = sha256_hex(canonical_json_bytes(evidence))
    s3 = AwsCliS3(profile=args.profile, region=args.region, runner=runner)
    result = apply_private_bundle(
        s3,
        bucket=args.bucket,
        expected_owner=account_id,
        scope_bytes=scope_bytes,
        authz_bytes=authz_bytes,
        approved_scope_sha256=args.approve_scope_sha256,
        approved_authz_sha256=args.approve_authz_sha256,
        expected_current_authz_etag=args.expected_current_authz_etag,
        expected_current_authz_version_id=args.expected_current_authz_version_id,
        expected_current_scope_etag=args.expected_current_scope_etag,
        expected_current_scope_version_id=args.expected_current_scope_version_id,
        expected_current_scope_sha256=args.expected_current_scope_sha256,
    )
    response = {"mode": "apply", "environment": args.environment, **result}
    if test_evidence_sha256 is not None:
        response["testEvidenceSha256"] = test_evidence_sha256
    return response


def _verify_isolated_test(args: argparse.Namespace) -> dict[str, Any]:
    domain = _strict_domain(args.add_domain)
    if domain not in ISOLATED_PRODUCTION_REPOS:
        raise BootstrapError("isolated test evidence is limited to the reviewed domain")
    if args.tenant_override:
        raise BootstrapError("isolated test evidence does not accept tenant overrides")
    if not _is_reviewed_production_pair(domain, args.canary_repo):
        raise BootstrapError("isolated test evidence requires the reviewed canary repository")
    registry = _load_json_file(args.registry, reject_duplicate_keys=True)
    reviewed_scopes = build_scope_registry(
        registry,
        expected_draft_count=args.expected_draft_count,
        tenant_overrides={},
        environment="test",
    )
    selected = [
        scope for scope in reviewed_scopes["scopes"] if scope["domain"] == domain
    ]
    if len(selected) != 1 or not _is_reviewed_production_pair(
        selected[0]["domain"], selected[0]["repo"],
    ):
        raise BootstrapError("isolated test evidence target is not exact")
    _require_isolated_repository(registry, domain, selected[0]["repo"], "test")

    runner = CommandRunner()
    account_id = _account_id(runner, args.profile)
    bindings = collect_verified_bindings(
        registry,
        environment="test",
        profile=args.profile,
        account_id=account_id,
        runner=runner,
        domain=domain,
    )
    s3 = InMemoryS3(
        profile=args.profile,
        region=args.region,
        environment="test",
        runner=runner,
    )
    _, test_snapshots = _read_live_test_private_bundle(
        s3, expected_owner=account_id,
    )
    _, live_scopes = _validated_scope_contract(test_snapshots["scope"])
    if live_scopes.get(domain) != selected[0]:
        raise BootstrapError("isolated test evidence target is not the exact live scope")
    rules = json.loads(test_snapshots["authz"])
    matching_rules = [
        rule for rule in rules
        if isinstance(rule, dict) and rule.get("domains") == [domain]
    ]
    expected_rule = build_authz_rules(
        {"version": 1, "scopes": [selected[0]]}, bindings, "test",
    )[0]
    if len(matching_rules) != 1 or matching_rules[0] != expected_rule:
        raise BootstrapError("isolated test authorization is not the reviewed live binding")

    owner = _strict_owner(registry.get("owner"))
    evidence = collect_test_green_evidence(
        runner=runner,
        s3=s3,
        owner=owner,
        account_id=account_id,
        profile=args.profile,
        region=args.region,
        test_commit=args.test_commit,
        test_run_id=args.test_run_id,
        canary_repo=args.canary_repo,
        canary_run_id=args.canary_run_id,
        expected_scope_bytes=test_snapshots["scope"],
        expected_authz_bytes=test_snapshots["authz"],
        canary_owner=_registered_repo_owner(registry, args.canary_repo),
    )
    return {
        "mode": "verify-test",
        "evidence": evidence,
        "evidenceSha256": sha256_hex(canonical_json_bytes(evidence)),
    }


def _verify_test(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "add_domain", None) is not None:
        return _verify_isolated_test(args)
    runner = CommandRunner()
    scope_bytes, authz_bytes, account_id = _generated_bundle(args, "test", runner)
    registry = _load_json_file(args.registry)
    owner = _strict_owner(registry.get("owner") if isinstance(registry, dict) else None)
    canary_owner = _registered_repo_owner(registry, args.canary_repo)
    s3 = AwsCliS3(profile=args.profile, region=args.region, runner=runner)
    evidence = collect_test_green_evidence(
        runner=runner,
        s3=s3,
        owner=owner,
        account_id=account_id,
        profile=args.profile,
        region=args.region,
        test_commit=args.test_commit,
        test_run_id=args.test_run_id,
        canary_repo=args.canary_repo,
        canary_run_id=args.canary_run_id,
        expected_scope_bytes=scope_bytes,
        expected_authz_bytes=authz_bytes,
        canary_owner=canary_owner,
    )
    return {
        "mode": "verify-test",
        "evidence": evidence,
        "evidenceSha256": sha256_hex(canonical_json_bytes(evidence)),
    }


def _rollback(args: argparse.Namespace) -> dict[str, Any]:
    require_environment_bucket(args.environment, args.bucket)
    runner = CommandRunner()
    registry = _load_json_file(args.registry)
    scopes = build_scope_registry(
        registry,
        expected_draft_count=args.expected_draft_count,
        tenant_overrides=_parse_overrides(args.tenant_override),
        environment=args.environment,
    )
    scope_bytes = canonical_json_bytes(scopes)
    account_id = _account_id(runner, args.profile)
    s3 = AwsCliS3(profile=args.profile, region=args.region, runner=runner)
    result = rollback_object(
        s3,
        bucket=args.bucket,
        key=args.key,
        expected_owner=account_id,
        restore_version_id=args.restore_version_id,
        approved_restore_sha256=args.approve_restore_sha256,
        expected_current_etag=args.expected_current_etag,
        canonical_scope_bytes=scope_bytes,
        environment=args.environment,
    )
    return {
        "mode": "rollback",
        "environment": args.environment,
        "bucket": args.bucket,
        "key": args.key,
        **result,
    }


def _add_generation_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--expected-draft-count", required=True, type=int)
    parser.add_argument("--tenant-override", action="append", default=[])
    parser.add_argument("--profile", required=True)
    parser.add_argument("--region", default="us-east-1")


def _add_recovery_selectors(parser: argparse.ArgumentParser) -> None:
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--recover-audiovisual", dest="recovery", action="store_const", const="audiovisual",
                          help="Recover the reviewed Audiovisual production grant.")
    recovery.add_argument("--recover-acordes", dest="recovery", action="store_const", const="acordes",
                          help="Recover the reviewed Acordes TEST grant.")
    recovery.add_argument("--recover-estructura", dest="recovery", action="store_const", const="estructura",
                          help="Recover the reviewed Estructura musical TEST grant.")


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    plan = commands.add_parser("plan", help="Verify sources and print hashes/metadata without writing.")
    _add_generation_arguments(plan)
    plan.add_argument("--environment", choices=ENVIRONMENTS)
    plan.add_argument("--test-bucket")
    plan.add_argument("--production-bucket")
    plan.add_argument("--add-domain", action="append")
    _add_recovery_selectors(plan)

    apply = commands.add_parser("apply", help="Conditionally write and read back one reviewed environment.")
    _add_generation_arguments(apply)
    apply.add_argument("--environment", required=True, choices=ENVIRONMENTS)
    apply.add_argument("--bucket", required=True)
    apply.add_argument("--add-domain", action="append")
    _add_recovery_selectors(apply)
    apply.add_argument("--expected-prior-scope-version-id")
    apply.add_argument("--expected-prior-scope-sha256")
    apply.add_argument("--approve-scope-sha256", required=True)
    apply.add_argument("--approve-authz-sha256", required=True)
    apply.add_argument("--expected-current-authz-etag", required=True)
    apply.add_argument("--expected-current-authz-version-id", required=True)
    apply.add_argument("--expected-current-scope-etag", required=True)
    apply.add_argument("--expected-current-scope-version-id", required=True)
    apply.add_argument("--expected-current-scope-sha256", required=True)
    apply.add_argument("--expected-current-authz-sha256")
    apply.add_argument("--test-commit")
    apply.add_argument("--test-run-id", type=int)
    apply.add_argument("--canary-repo")
    apply.add_argument("--canary-run-id", type=int)
    apply.add_argument("--approve-test-evidence-sha256")

    verify_test = commands.add_parser(
        "verify-test",
        help="Prove a successful test workflow, stack, private bundle, Lambda, and IAM denial probe.",
    )
    _add_generation_arguments(verify_test)
    verify_test.add_argument("--add-domain", action="append")
    verify_test.add_argument("--test-commit", required=True)
    verify_test.add_argument("--test-run-id", required=True, type=int)
    verify_test.add_argument("--canary-repo", required=True)
    verify_test.add_argument("--canary-run-id", required=True, type=int)

    rollback = commands.add_parser("rollback", help="Restore one prior version as a new conditional version.")
    _add_generation_arguments(rollback)
    rollback.add_argument("--environment", required=True, choices=ENVIRONMENTS)
    rollback.add_argument("--bucket", required=True)
    rollback.add_argument("--key", required=True, choices=(AUTHZ_KEY, SCOPE_KEY))
    rollback.add_argument("--restore-version-id", required=True)
    rollback.add_argument("--approve-restore-sha256", required=True)
    rollback.add_argument("--expected-current-etag", required=True)
    args = parser.parse_args(argv)
    selected = getattr(args, "add_domain", None)
    incident = getattr(args, "recovery", None)
    if incident is not None:
        environment, domain, _ = RECOVERY_INCIDENTS[incident]
        if selected != [domain] or args.environment != environment:
            parser.error(f"--recover-{incident} requires its exact environment and domain selector")
        if args.command == "apply" and (
            not args.expected_prior_scope_version_id
            or not SHA256_PATTERN.fullmatch(args.expected_prior_scope_sha256 or "")
        ):
            parser.error("recovery apply requires the reviewed prior scope version and SHA-256")
    elif args.command == "apply" and (
        args.expected_prior_scope_version_id is not None or args.expected_prior_scope_sha256 is not None
    ):
        parser.error("prior scope approvals require an exact recovery selector")
    if selected is not None:
        if len(selected) != 1:
            parser.error("--add-domain requires exactly one domain")
        args.add_domain = _strict_domain(selected[0])
        if args.tenant_override:
            parser.error("isolated onboarding does not accept tenant overrides")
        if args.command == "plan":
            args.environment = args.environment or "test"
            selected_bucket = args.test_bucket if args.environment == "test" else args.production_bucket
            other_bucket = args.production_bucket if args.environment == "test" else args.test_bucket
            if selected_bucket is None or other_bucket is not None:
                parser.error("isolated plan requires only its selected environment bucket")
        if (
            args.command in {"plan", "apply"}
            and args.environment == "production"
            and args.add_domain not in ISOLATED_PRODUCTION_REPOS
        ):
            parser.error("isolated production onboarding is limited to reviewed domains")
        if args.command == "verify-test" and not _is_reviewed_production_pair(
            args.add_domain, args.canary_repo,
        ):
            parser.error("isolated test evidence is limited to a reviewed domain and its exact repository")
        if args.command == "apply" and args.expected_current_authz_sha256 is None:
            parser.error("isolated apply requires --expected-current-authz-sha256")
        if args.command == "apply" and args.environment == "production" and any(value is None for value in (
            args.test_commit, args.test_run_id, args.canary_repo,
            args.canary_run_id, args.approve_test_evidence_sha256,
        )):
            parser.error("isolated production apply requires approved machine-readable test evidence")
    elif args.command == "plan" and (
        args.environment is not None or args.test_bucket is None or args.production_bucket is None
    ):
        parser.error("global plan requires both environment buckets and no environment selector")
    elif args.command == "apply" and args.expected_current_authz_sha256 is not None:
        parser.error("--expected-current-authz-sha256 requires --add-domain")
    return args


def main(argv: Optional[list[str]] = None) -> int:
    try:
        args = parse_args(argv)
        if args.command == "plan":
            result = _plan(args)
        elif args.command == "apply":
            result = _apply(args)
        elif args.command == "verify-test":
            result = _verify_test(args)
        else:
            result = _rollback(args)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except BootstrapError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
