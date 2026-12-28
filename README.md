# Zoolanding Config Authoring

Agent entrypoint: [AGENTS.md](./AGENTS.md). Historical changes: [changelog/README.md](./changelog/README.md).

This Lambda handles create, pull, update, publish, and lifecycle status changes for site draft packages.

## Responsibilities

- Create a new site registry record.
- Store authoring payload files into the versioned S3 layout.
- Validate proposed aliases inside the versioned draft package without mutating public alias metadata or lookup records during draft upsert.
- Pull a draft or published package back into the local draft format.
- Publish the current draft pointer for `production` or `test`.
- Mark a site as `active`, `maintenance`, or `suspended`.
- Require signed AWS IAM deploy identity for authoring actions.
- Index optional content hub package metadata for blog/article features while preserving the same draft-package S3 layout.
- Validate generic server-only feature descriptors and bind them to one authorized tenant/draft scope before any package write.
- Keep package versions immutable and revalidate their exact object set, manifest, and hashes before moving draft or published pointers.
- Inspect only deterministic notification-secret metadata; this service never reads secret values.

## AWS dependencies

- DynamoDB table: `zoolanding-config-registry`
- S3 bucket: `zoolanding-config-payloads`
- API Gateway: `POST /config-authoring`
- CloudWatch Logs

## Environment variables

- `CONFIG_TABLE_NAME`
- `CONFIG_PAYLOADS_BUCKET_NAME`
- `ENVIRONMENT_NAME`
- `LOG_LEVEL`
- `DEPLOY_AUTHZ_CONFIG_S3_KEY`

`DEPLOY_AUTHZ_CONFIG_S3_KEY` points to a JSON array in `CONFIG_PAYLOADS_BUCKET_NAME`. Every rule has six required keys: one IAM role ARN, one valid `tenantId`, one valid `draftId`, one canonical domain, the current stack environment, and unique code-owned actions. The only optional key is the closed `catalog` enrollment described below. Wildcards, plural role fields, other extra keys, unknown actions, duplicate roles/domains/drafts/catalog IDs, or one malformed entry reject the complete authorization object. Example:

```json
[
  {
    "roleArn": "arn:aws:iam::123456789012:role/example-draft-test-deploy",
    "tenantId": "example-draft",
    "draftId": "example-draft",
    "domains": ["example.com"],
    "environments": ["test"],
    "actions": ["createSite", "upsertDraft", "publishDraft", "getSite"]
  }
]
```

Each bucket contains rules for only its own environment. Production uses the corresponding production role ARN and `"production"` environment; test and production keep the same reviewed tenant/draft IDs.

## Deploy

`ConfigAuthoringFunction` uses the generated `.build/config-authoring` `CodeUri`. Run `python tools/build_lambda_artifact.py` before `sam validate` or `sam build`; the builder copies exactly three Python modules and five code-owned JSON schemas. CI verifies the same eight-file inventory. The builder rejects symbolic links, Windows junctions, and build paths whose resolved location escapes the repository before cleanup or inventory traversal. `.aws-samignore` is defense in depth, not artifact evidence.

Each credential-free validation job checks promotion provenance, runs tests, builds and normalizes the allowlisted SAM artifact, verifies its source-bound manifest, and publishes an immutable artifact ID, coordinated name, and outer-manifest SHA-256 as job outputs. The dependent OIDC job validates those outputs first, downloads only that artifact ID, independently verifies the outer digest, strict inner hashes, and exact transported file set, and then uses inline, fail-closed CloudFormation and Lambda-package checks. It does not check out the repository, install Python, or execute repository scripts. The complete GitHub API promotion-provenance check runs inline immediately before AWS credentials, and every action is commit-pinned; SAM CLI is fixed at `1.163.0`. A failed deploy-job rerun consumes the same validation-job outputs, so it does not rebuild or replace the reviewed artifact boundary.

Production requires an exact two-parent promotion with the same Git tree as the promoted test parent. Its credential-free validation job resolves the single immutable artifact from that exact successful test run by ID, re-verifies its manifest and bytes, compares the current candidate template with the promoted test template, and republishes those exact bytes behind the current production run's ID/name/digest outputs. The OIDC job performs the same independent transport checks before using those bytes. Only dependent deployment jobs receive GitHub OIDC permission.

For repeatable deployments from this repository:

The checked-in `samconfig.toml` includes only explicit `test` and `prod` deployment profiles in `us-east-1`. Development is local-only and has no AWS stack, bucket, table, or deploy profile.

- `test` uses `zoolanding-config-registry-test` and `zoolanding-config-payloads-test`.
- `prod` uses the existing production table and bucket names.

The checked-in deploy profiles use the parallel `system/deploy-authz-v2.json` key. Bootstrap and validate that object in the environment's private config bucket before deploying the new Lambda; missing or malformed authorization configuration denies every request. The legacy `system/deploy-authz.json` object remains untouched so the currently deployed role-name runtime and a protected code rollback keep their original contract.

### Native TEST review after a completed update rollback

The native TEST baseline collector accepts `UPDATE_ROLLBACK_COMPLETE` in addition
to `CREATE_COMPLETE` and `UPDATE_COMPLETE`. This only prepares a fresh review;
it neither retries a consumed change set nor treats a failed update as a release.
The exact existing TEST stack/account/region must match, its complete inventory
must contain no failed or in-progress resource, and its sole Lambda must be the
existing `ConfigAuthoringFunction`. That function must be `$LATEST`, `Active`,
and `Successful`, with its exact identity, revision, and a valid code checksum.
Missing or paginated inventory is rejected rather than silently truncated.

Before approving recovery, inspect the failed resource event and independently
verify that the current function checksum belongs to the restored release.
The collector seals that actual configuration, including checksum/revision, and
the current stack status into the private native baseline. The review digest
binds those bytes; execute rereads and compares the complete baseline unchanged.
Recovery still permits only one nonreplacement `ConfigAuthoringFunction.Code`
modification using the exact retained change-set ARN and approved digest.
Post-execution readiness still requires `UPDATE_COMPLETE`; failed, incomplete,
initial rollback, or deleted stack states are not accepted recovery baselines.

A version-pinned code package requires the actual deploy/CloudFormation authority
to read that exact S3 object version. Diagnose and review that authority before
another attempt; accepting a healthy rollback baseline adds no IAM permission,
changes no authorization object, and removes no S3 version pin. Production and
the separate `AWS-live-snapshot/v1` state contract are unchanged.

### Explicit AWS-observed TEST recovery

`tools/aws_live_snapshot.py` provides the separate `AWS-live-snapshot/v1` operator contract. It does not replace an expired GitHub release, rebuild a ZIP, or weaken the current eight-file artifact verifier. Historical compatibility accepts only the reviewed seven-file ZIP, its fixed full source SHA, exact object/version digests, size, and per-file hashes. The original GitHub artifact is not claimed to exist.

`Rollback Test` requires an explicit provenance mode and a reviewed current TEST tooling SHA plus the SHA-256 of the LF-normalized rollback workflow. `GitHub-release` remains the default and requires the original successful run, unexpired artifact by immutable ID, source SHA, and manifest digest. Both modes execute current tooling. The GitHub path reads historical source blobs only as data through `tools/verify_recorded_release.py`, then runs the unchanged eight-file verifier; it never checks out or executes historical release helpers. Missing historical files or provenance fail closed.

The AWS mode has four operator operations; run `python tools/aws_live_snapshot.py --help` for the safe arguments:

1. `observe` performs two complete read-only collections. It binds the account, region, exact existing TEST stack, logical/physical function mapping, Original and Processed templates, all six parameters, complete resource inventory, Lambda checksum/revision/configuration, version-specific S3 ZIP bytes and safe file inventory. Only fixed labels, counts and hashes are printed.
2. `capture` requires the reviewed observation hash and an in-memory selection containing only `snapshotKey`. It conditionally creates one AES256-encrypted metadata record in the existing private run-scoped release prefix, reads back that exact object version, and repeats the baseline proof. It never uploads or rebuilds code. A post-write failure may leave an unaccepted metadata record; the tool neither retries nor deletes it.
3. `plan` requires the approved private record hash and a selection containing exactly `snapshotKey` and `snapshotVersionId`. It re-reads that immutable record and the original ZIP, preserves the current configuration, and changes only the prior function's version-pinned `CodeUri`. Parameters use `UsePreviousValue`. Template, parameter, resource identity, IAM or non-code Lambda-configuration drift blocks recovery. A plan approved before a new deployment is not the fresh plan for recovering that deployment.
4. `recover` additionally requires the fresh reviewed plan hash and a unique `recovery-{run}-{attempt}` name. It creates only an UPDATE change set, reuses the owning identity/parameter/no-removal/no-replacement reviewer, additionally permits only the approved Lambda's Code property, rechecks the exact live baseline and change-set ARN, then executes. Postchecks repeat exact version/ZIP verification and stack/Lambda readiness. A failed postcheck is a failure, never an automatic retry or restoration of authorization objects.

AWS can update its managed runtime patch when function code is updated ([AWS runtime update modes](https://docs.aws.amazon.com/lambda/latest/dg/runtimes-update.html)). Recovery therefore distinguishes the provider-owned `RuntimeVersionConfig.RuntimeVersionArn` from user-controlled configuration. A patch difference between deployments is accepted only for the existing Python 3.13 ZIP function, valid same-region runtime ARNs with no error or extra metadata, and a live `GetRuntimeManagementConfig` result that exactly matches the unchanged processed template's `Auto` or `FunctionUpdate` mode. An omitted template setting means AWS's default `Auto` mode. A manual pin never receives this exception. Runtime family, architecture, role, environment, all other function fields, templates, parameters and resources must still match.

The original private snapshot is not rewritten. Every full observation and fresh plan retains the actual current runtime ARN; a patch change during observation, review or immediately before execution still fails closed. The plan also binds the live runtime-management setting, rechecks it before execution and validates it after recovery. This restores only code, not an older AWS runtime patch. Missing read permission, an out-of-band runtime-management change, unknown provider fields or errors deny the operation without falling back to a looser comparison. No new permission is granted by this tool.

Raw templates, operational selectors, object VersionIds, Lambda environment values and the private record remain in memory or the existing private S3 channel. Supply the closed selection through `CONFIG_TEST_RECOVERY_SELECTION_JSON`; the workflow consumes the TEST Environment secret of that name. Never put this selection in public workflow inputs, command-line arguments, files, logs, issue comments or GitHub artifacts. Capture prints the record version's hash, not its value; pass the exact version into the secret only through the approved private operator channel. Snapshot hashes are review bindings, not signatures or permission grants.

The SDK and YAML parser are lazy-loaded operator-only dependencies (`boto3==1.43.81`, `botocore==1.43.81`, `PyYAML==6.0.2`); they are not packaged with the Lambda. Source/tooling pins are checked against committed bytes before the CLI contacts AWS. Network failures are sanitized, SDK requests use one total attempt, and wire/debug logging must remain disabled.

Operational readiness requires the actual principal to read the exact prior object version and private snapshot version (`s3:GetObjectVersion`), inspect Original/Processed templates (`cloudformation:GetTemplate`), enumerate the existing stack (`cloudformation:ListStackResources`) and read runtime management for its exact function (`lambda:GetRuntimeManagementConfig`), in addition to the existing stack/Lambda reads and reviewed change-set permissions. Capture also needs the already-owned private-prefix conditional `PutObject` permission. Optional bucket-control introspection is not an added gate: the approved owning private bucket contract is reused, with exact owner/version readback. This tool never grants permissions, modifies IAM, touches production or authorization objects, changes retention/protection, or publishes a draft. Do not deploy the new code until the private capture, fresh consumer readiness and owning release approvals are complete.

### Private server-scope bootstrap

`tools/bootstrap_server_scopes.py` is the operator-only bootstrap for the private scope registry and runtime authorization object. It is not part of the Lambda artifact. It derives the exact draft set from the hub's `docs/drafts-registry.json`, resolves an optional entry-level GitHub owner with the registry owner as the default, verifies each resolved repository's environment-scoped `DRAFT_DOMAIN` and `AWS_ROLE_ARN`, and verifies the matching IAM role's exact GitHub OIDC trust before generating any bytes. The operator's authenticated GitHub profile must have read access to the required Environment variables and OIDC metadata for every resolved repository; missing cross-owner access fails closed and must not be replaced with inferred values. Registry version 2 requires every draft to declare exactly `deploymentEnvironments: ["test"]` or `deploymentEnvironments: ["test", "production"]`; version 1 remains compatible only for registries whose complete draft set belongs to both environments.

The expected IAM role name follows the hub's canonical domain and environment. Names that would exceed IAM's 64-character limit use a shortened stem with the domain's SHA-256 suffix. The registered repository slug still identifies the GitHub OIDC subject, `draftId` and default `tenantId`.

The reviewed ID rule is deliberately small:

- `draftId` is the canonical draft repository slug.
- `tenantId` is the same isolated repository slug unless an explicit reviewed override is supplied.
- Zoosite currently uses the explicit `zoositioweb.com.mx=zoosite` tenant override; its `draftId` remains its repository slug.
- Sharing a tenant across drafts always requires another explicit reviewed override.

Plan from the authoring repository without writing AWS state:

```powershell
python tools/bootstrap_server_scopes.py plan `
  --registry ..\zoolandingpage\docs\drafts-registry.json `
  --expected-draft-count 13 `
  --tenant-override zoositioweb.com.mx=zoosite `
  --profile ADMIN-AIM-CLI `
  --region us-east-1 `
  --test-bucket zoolanding-config-payloads-test `
  --production-bucket zoolanding-config-payloads
```

Review and retain only the plan's safe metadata: counts, SHA-256 values, bucket state, ETags, version IDs, lengths, and timestamps. Do not capture generated object bodies, GitHub variable dumps, IAM responses, credentials, or environment values. The initial plan must prove exactly 13 test scopes and rules, exactly 12 production scopes and rules, production as an exact subset of test, enforced bucket ownership, all four S3 public-access blocks, and the reviewed current scope and v2 authorization ETag/version/SHA-256 values when present. The expected draft count remains 13 because it reviews the complete registry before environment filtering. The plan reports `productionScopesSubsetOfTest`, whether the scope bytes happen to be stable across environments, and each environment's `scopeUpdateMode` as `create`, `idempotent`, or `append`.

Use `apply --help` for the conditional write arguments. Apply test first with the exact plan hashes and reviewed current metadata. Use the literal `MISSING` triplet when the planned current scope does not exist, and the literal `MISSING` ETag/version pair when the planned v2 authorization object does not exist. Missing objects use `If-None-Match: *`; an unchanged scope is idempotent; an update uses `If-Match` only when it strictly appends canonical drafts without changing or removing any existing mapping. The scope is written first, the complete v2 authorization object is generated second, and both current and version-specific objects are read back exactly. A partial failure can therefore leave a new scope without a grant, never a grant without its scope. The tool reports prior v2 versions and hashes when they exist; the separate legacy authorization key is never a bootstrap or rollback target. It refuses an unknown or environment-mismatched bucket, disabled versioning, non-enforced ownership, incomplete public-access block, changed object metadata, unreviewed hashes, scope mutation/deletion, duplicate bindings, or non-exact OIDC trust.

Production requires this evidence chain, in order:

1. Apply the reviewed private bundle to test under `system/server-scopes.json` and the parallel `system/deploy-authz-v2.json` key. Both use conditional/versioned writes and exact readback; never overwrite or delete the legacy `system/deploy-authz.json` key.
2. Promote the authoring repository only through `feature -> dev -> test`. The test workflow accepts exactly a two-parent merge whose first parent is the previous `test` tip and whose second parent is the current `dev` tip, and it requires the merge commit's Git tree to equal that exact source-tip tree. Conflict resolution or other untested merge-result bytes fail closed.
3. Let `Deploy Test` finish successfully. Its credential-free validation job emits the exact artifact ID/name/digest handoff described above. The OIDC deploy job consumes only that handoff, packages the verified normalized bytes under a unique run prefix in the environment's private payload bucket, creates one deterministically named CloudFormation change set, waits for and describes that exact ARN, rejects removals and every `Replacement` value other than `False` or absent, then executes only that reviewed ARN. An exact CloudFormation no-change response is deleted and treated as a no-op.
4. Dispatch `Deploy test draft` in one canonical draft repository after the authoring test run. This is the positive signed authorization canary; the unsigned endpoint probe must independently return `403`. The dispatch must run the current protected `test` tip, and that tip must remain an exact two-parent merge from the current `dev` tip with one merged `dev -> test` pull request and a merge tree identical to the `dev` tree.
5. Run `verify-test` with the exact attempt-1 authoring test commit/run and canonical attempt-1 draft canary repository/run. The verifier re-collects and binds the active workflow paths and IDs, run IDs/attempts/status/conclusion/commit/path/event/timestamps, dispatch ref, merge commit/parents/tree, associated pull request repositories/branches/SHAs, current `dev` tip, stack `FunctionUrl`, its exact Lambda ARN plus `AWS_IAM`/`BUFFERED` URL configuration, current scope/authz S3 version IDs and hashes, canary timing, unsigned `403`, workflow artifact manifest, deployed Lambda ZIP bytes, and Lambda `CodeSha256`/revision to the source commit. Authoring completion, pull-request merge, the GitHub Environment `AUTHORING_ENDPOINT` update, and scope/authz last-modified times must all be strictly earlier than the canary run's `created_at`; equality fails closed because timestamp resolution does not prove ordering within the same instant. `AUTHORING_ENDPOINT` must equal the exact stack `FunctionUrl`. After all artifact work, the verifier immediately re-reads both run objects, the authoring and canary workflows, authoring `test` ref, canary `test`/`dev` refs and commit trees, associated pull request, endpoint value/timestamp, stack/resource, Lambda code and Function URL configuration, bucket controls, current scope/authz metadata and bytes, and unsigned denial; every final value must equal the initially validated snapshot. A concurrent rerun or any other drift aborts evidence emission. Correcting the variable after an old run cannot validate that run. Retain the safe evidence object and `evidenceSha256` outside the repository. Production `apply` requires those identifiers and the exact approved evidence hash, then re-collects the live evidence instead of trusting a saved claim. A canary-run artifact that records the endpoint at execution time is a stronger future binding and requires a separately promoted draft-workflow change.
6. Only after that gate, enable production bucket versioning, read back `Enabled`, and apply the production bundle. Promote code only through `test -> main`; production requires the same exact tree rule, a unique successful `Deploy Test` run for the second parent, and that run's exact manifest-bound SAM artifact resolved by immutable artifact ID. Before creating production exposure, the OIDC job downloads the current live test Lambda ZIP and proves its `CodeSha256` and all eight files' bytes equal the promoted artifact using the inline standard-library verifier. After packaging production, it parses the JSON template with duplicate-key rejection, validates the exact run-scoped S3 bucket and key, downloads that exact production ZIP, and requires its full `CodeSha256` and contents to equal the bound live test artifact before it creates the change set. It re-reads the test `CodeSha256` immediately before executing the reviewed change set. The post-deploy test/production `CodeSha256` comparison remains defense in depth.

Do not add lifecycle rules and do not delete versions. Do not capture generated object bodies, GitHub variable dumps, IAM responses, credentials, or environment values in evidence. GitHub workflow artifacts are retained for seven days so the production gate can inspect the exact tested build. S3 packaging uses a unique `system/deploy-artifacts/{commit}/{run}/{attempt}` prefix and currently has no automatic cleanup: the present eight raw source files total about 132,353 bytes, or about 0.132 GB per 1,000 runs before ZIP compression (excluding request charges and template overhead). Measure actual stored versions before budgeting; a prefix-scoped lifecycle policy remains a separate cost/rollback decision. The deployment workflows are the supported path; do not bypass their deterministic reviewed change-set flow with a direct `sam deploy` command.

Rollback uses `rollback --help` to copy an explicitly approved prior version back as a new conditional version. It never deletes or mutates historical versions. A scope-registry rollback is allowed only when the prior bytes are identical to the current canonical registry. An authorization rollback may restore earlier role ARNs, but its rules must still exactly cover every current canonical scope, AWS account, environment, domain, tenant/draft ID, and code-owned action. Legacy `roleName` or differently shaped authorization versions are intentionally not restorable. If only the Lambda/runtime release is faulty, roll back the stack or Lambda release while retaining the canonical authorization object. S3 versioning cost is driven by the full bytes retained for every version plus the associated S3 requests; calculate it from measured object sizes and version counts rather than assuming a fixed monthly amount.

Scope removals, canonical ID changes, and tenant split/merge migrations are outside Phase 1. They require a separately reviewed migration and must not be represented as an append or rollback.

### Isolated additive onboarding

For an explicitly reviewed single-draft onboarding, `plan`, `apply`, and `verify-test` accept `--add-domain` with exactly one canonical registry domain. TEST planning accepts one selected canonical draft, while isolated evidence and production accept only the reviewed pairs `zooberiahsystems.com` / `draft-zooberiahsystems-com` and `dipsydoo.com.mx` / `draft-dipsydoo-com-mx`, plus the 47 explicit Lynx Pardelle offer pairs listed in `LYNX_OFFER_REPOS`. The latter require the exact domain, repository slug, and `LynxPardelle` GitHub ownership in every isolated environment. All isolated paths reject multiple selectors and tenant overrides. Global commands without this flag retain their full-inventory verification and cross-owner failure; rollback is unchanged.

The operator validates the local registry and expected count, but reads GitHub Environment/OIDC metadata and IAM evidence only for the selected draft. It rejects a mismatched role before querying IAM. Both private objects in the selected environment must already exist as exact canonical JSON with valid scope/grant mappings. Existing grants are structurally validated and preserved in memory, not re-certified against their repositories. The selected draft receives repository-derived IDs and the existing four canonical actions; collisions or conflicting/one-sided entries fail closed. No IAM/GitHub permissions or existing grants are changed.

Use a separate ignored operator environment with `boto3==1.43.81` and `botocore==1.43.81` installed from HTTPS PyPI. These are lazy-loaded operator dependencies, not Lambda or CI dependencies. The isolated S3 body transport uses in-memory SDK bytes/streams and explicitly permits only one total SDK attempt; existing CLI metadata checks are reused. The global AWS CLI transport is unchanged. Do not enable SDK wire/debug logging, save private bodies or dump environment variables.

For an isolated TEST plan, supply the registry, expected count, profile, region, `--test-bucket`, and `--add-domain`; omit the production bucket. For the closed production plan, use `--environment production`, the production bucket, and the selected reviewed domain; omit the test bucket. Review only the emitted safe counts, hashes, ETags, VersionIds, and preservation results. Isolated apply repeats the selected environment and adds `--expected-current-authz-sha256`; both baseline ETag/VersionId/SHA-256 triples and both candidate hashes must match the reviewed plan. `MISSING` is not an isolated-onboarding baseline.

Production apply also requires the approved machine-readable TEST evidence fields used by the global production gate. Run `verify-test` with `--add-domain`, the exact authoring TEST commit/run, and the later canary run from the matching reviewed repository to produce that evidence and its approval hash without writing AWS state. This closed verifier reads GitHub/IAM metadata only for the selected draft's exact TEST repository, then reads the same current/versioned live TEST bundle and invokes the same evidence collector used at production apply; the global verifier remains unchanged when the selector is absent. It proves the selected draft's exact scope and TEST role binding are already live, validates the complete TEST authorization shape, and accepts only the matching draft repository as the signed canary. Production apply additionally requires the complete candidate production scope mapping to be an exact subset of the live TEST mapping. The retained authoring artifact must have exactly the workflow's coordinated `config-authoring-test-{runId}-{attempt}-{sha}` identity, one positive immutable artifact ID, and matching run, `test` branch, and source SHA metadata; prefixes, duplicates, later attempts, unbound metadata, expired artifacts, and paginated ambiguity fail closed. Production and TEST authorization rules remain environment-specific and are validated independently rather than compared as raw bytes. The current production objects predate stored S3 checksum metadata; only that production baseline may omit `ChecksumSHA256`, while AES256 encryption, JSON content type, exact length, stable current/versioned bytes, ETag, VersionId, and computed SHA-256 remain mandatory. Every new object version includes and verifies its S3 checksum.

An exact existing target produces a true no-op: neither object is written and no version is created. An addition inserts only the new sorted scope and appends the new authorization rule without reordering or changing any existing canonical entry bytes. It writes scope first, rechecks the pair, then conditionally writes authz and reads both current/versioned results back. `If-Match` conditions ETag, not VersionId; version/hash rechecks do not make two S3 keys atomic. A race or failure can leave the new scope without its grant. Errors are sanitized and stop without automatic retry or repair; a one-sided state requires a separately reviewed recovery decision. Never restore or delete shared objects to force onboarding through.

This tool is outside the Lambda artifact. Release its source through a feature-to-dev PR with successful CI and reviewed changes, then execute the reviewed merged SHA locally. Do not promote the authoring service to `test` merely to run this operator when the current production evidence gate can already be satisfied, because that push starts a service deployment. If production apply lacks a valid current attempt-1 `Deploy Test` push run and retained artifact, it remains blocked; the only supported recovery is a separately reviewed exact `dev -> test` promotion through the normal protected workflow, followed by a successful attempt-1 authoring run and a later signed draft canary dispatch. Before that merge, inspect only the presence/empty state of the repository-level `AUTHORING_TEST_PROMOTION_SELECTION_JSON` variable without printing its value. It must be absent or empty: an exact nonempty THN selector intentionally takes the source-only path and creates no deploy artifact, while a stale nonempty selector fails the first attempt. Remove a stale selector through the approved GitHub variable operation, verify the absent/empty state again, and only then merge the protected promotion. Do not restore a stale selector; a future THN source-only promotion must set a newly reviewed exact selector and clear it after use. Never bypass or weaken the evidence gate. Draft content still follows its own protected `dev -> test` promotion after the isolated grant and integration gates are verified.

#### Workshop TEST registration after a deliberate withdrawal

The isolated TEST selector for `taller-piloto.zoolandingpage.com.mx` preserves the
reservation left by the reviewed November withdrawal. Its previous permission
must remain absent. The operator accepts only the two reviewed pairs of
complete object fingerprints for this one test-only repository. It projects
active scopes in memory for the existing one-to-one validation, preserves the
full append-only scope history in the proposed payload and checks the entire
output pair. A partial write, altered inventory, retired identity in the
registry, different role or unrelated grant must stop the operation.

Use the normal isolated plan and conditional apply procedure above. Re-run the
plan and require `noop` with unchanged versions. This path does not support
production, recreate a retired permission or relax global restore validation.
The actual scope and authorization objects never belong in the repository.

#### Audiovisual production scope-only recovery

Use the reviewed operator source for the interrupted production onboarding of
`curso-produccion-audiovisual.music.lynxpardelle.com`. Run the usual isolated
production `plan` with that exact `--add-domain` and `--recover-audiovisual`.
The read-only plan verifies the current scope and authorization versions and reads
the immediate preceding scope version for the exact key. It accepts
`updateMode: recover-authz` only when the current canonical scope equals that
prior version plus the selected identity and the current authorization still
covers exactly the prior scope. The prior pair must contain 17 scopes and grants,
the current pair must have 18 scopes and 17 grants, and the candidate must have
18 scopes and grants. The candidate retains every existing grant.
Keep the canonical objects in memory. Review the safe current and prior version
metadata and the candidate hashes.

Obtain fresh `verify-test` evidence for this exact draft after the live TEST
bundle stabilizes. Repeat the usual isolated production `apply` with
`--recover-audiovisual` and the fresh review inputs. Pass the plan's
`priorScope.versionId` and `priorScope.sha256` as
`--expected-prior-scope-version-id` and `--expected-prior-scope-sha256`.
The apply revalidates that prior version, the current pair, the candidate digests,
the selected role trust, and the approved TEST evidence and scope subset. Keep
other scope and authorization operators idle through readback. S3 conditions the
grant write on ETag. The operator rechecks the exact authorization version
immediately before that write and verifies the stored version and hash after it.

Expect `scopeWritten: false` and `authzWritten: true`, the same scope version and
hash, and one new authorization version. Re-run the normal isolated production
`plan` with the exact selector to verify `updateMode: noop`. If the recovery plan
or readback diverges, stop and review the exact state again. Recovery leaves the
prior versions in place.

#### Acordes TEST scope-only recovery

Use the same approved recovery protocol with `--recover-acordes`,
`--environment test`, and the exact `--add-domain masterclass-acordes.music.lynxpardelle.com`.
The read-only plan requires the immediate previous scope version with 36 canonical
scopes and grants, the current version with 37 scopes and 36 grants, and a
37-grant candidate that adds only Acordes. Review the prior version and hash,
both current ETag/version/SHA-256 triples, and both candidate hashes. Apply with
the same selector, the normal TEST trust checks, and those exact approvals.
Expect one authorization write, unchanged scope metadata and bytes, and a normal
isolated TEST plan returning `updateMode: noop`.

Isolated S3 transport exceptions expose fixed `operation` and `family`
categories covering the logical object read, metadata check, or write. Retain
only those categories in operator logs. For an apply error, classify both
current and version-specific objects before deciding how to proceed. The SDK
still makes one attempt for each call.

#### Estructura musical TEST scope-only recovery

Use the same reviewed TEST recovery with `--recover-estructura`,
`--environment test`, and the exact
`--add-domain masterclass-estructura-musical.music.lynxpardelle.com`.
The plan requires 39 scopes and grants at the preceding version, 40 scopes and
39 grants currently, and a 40-grant candidate that adds only Estructura musical.
Review the prior scope version and hash, both current ETag/version/SHA-256 triples,
and both candidate hashes. Apply with the same selector and approvals. Verify
one authorization write, unchanged scope metadata and bytes, and a normal TEST
plan returning `updateMode: noop`.

The isolated operator opens a new SDK client and HTTP connection pool for each
conditional PUT, using the same authenticated session, region, and SDK config
as its read client. Each write gets one SDK attempt. The operator closes that
client after the request and keeps the existing conditional writes and readbacks.

Use the output `ApiUrl` as the base for the local draft round-trip CLI in the main app repo.

Current deployed endpoint:

```text
https://2dvjmiwjod.execute-api.us-east-1.amazonaws.com/Prod/config-authoring
```

## Supported actions

- `createSite`
- `upsertDraft`
- `getSite`
- `publishDraft`
- `reconcileCatalog` (requires an enrolled source's existing `publishDraft` permission)
- `setSiteStatus`

Proposed production aliases are authored in `site-config.json` through an optional `aliases` array. Proposed test aliases are authored under `site-config.json.environments.test.aliases`.

Draft upsert keeps those proposals only inside the versioned package. Public alias metadata, claim, and revocation remain unchanged until Zoolanding defines an explicit alias allowlist and an atomic ownership/collision contract. Do not treat a successful draft upsert as an alias claim.

`publishOnCreate` is unsupported. Publication always requires the separately authorized `publishDraft` action.

## Route-bound languages

A route may opt into a fixed language with an optional `language` field in the exact domain-root `{domain}/site-config.json`. When present, the value must use the runtime's restricted BCP 47 grammar: a two- or three-letter language, optional script, optional two-letter or three-digit region, and optional valid variant subtags, separated only by hyphens and already in canonical casing. The normalized value must appear in `site.i18n.supportedLanguages`; both string entries and language-definition objects with a `code` are supported. Two routes may share a `pageId` when their languages differ, but the same `(pageId, language)` pair is rejected.

```json
{
  "routes": [
    {"path": "/campaign/eng", "pageId": "campaign", "language": "en"},
    {"path": "/campaign/zh", "pageId": "campaign", "language": "zh"}
  ],
  "site": {
    "i18n": {
      "defaultLanguage": "es",
      "supportedLanguages": ["es", {"code": "en"}, {"code": "zh"}]
    }
  }
}
```

`createSite` and `upsertDraft` reject invalid route-language contracts before any S3 or DynamoDB write. A nested or case-altered file named `site-config.json` is not a second configuration candidate and is rejected as `invalid_site_config_path`; metadata derivation reads only the exact domain-root path. `publishDraft` reloads the immutable package and applies the same path and language validation before moving a publication pointer. Validation reads the payload without normalizing or rewriting authored supported-language definitions, so accepted site configuration and registry routes round-trip unchanged. Existing routes that omit `language` retain their prior behavior and do not require an i18n block.

## Optional public catalog contract

The exact domain-root `site-config.json` may declare a closed `catalog` object
containing only `entries`. This opt-in declaration describes public website or app
listings; it does not register an alias or publish a corporate catalog by itself.
Packages without `catalog` retain their existing behavior. An empty `entries`
array is valid and explicitly declares no active listings for that version.

```json
{
  "routes": [{"path": "/guitarra", "pageId": "guitar"}],
  "catalog": {
    "entries": [{
      "entryId": "guitarra",
      "kind": "website",
      "path": "/guitarra",
      "title": "Clases de guitarra",
      "description": "Práctica guiada de guitarra acústica y eléctrica.",
      "imageUrl": "https://example.com/images/guitarra.webp",
      "imageAlt": "Guitarra acústica y eléctrica.",
      "enabled": true,
      "category": "music",
      "builtWith": "zoolandingpage"
    }]
  }
}
```

Each of at most 32 entries is closed and requires `entryId`, `kind`, `path`,
`title`, `description`, `imageUrl`, `imageAlt`, and a strict boolean `enabled`.
Only `category` and `builtWith` are optional. `kind` is `website` or `app`;
`builtWith`, when present, is `zoolandingpage` or `zoositioweb`. Disabled entries
are valid retirement declarations and follow the same validation rules.

| Field | Constraint |
| --- | --- |
| `entryId`, `category` | Lowercase alphanumeric segments separated by single hyphens; maximum 64 and 48 characters respectively. |
| `path` | At most 256 characters; exact existing static route. `/` is valid, otherwise slash-separated ASCII segments using letters, digits, `.`, `_`, `~`, or `-`. No trailing slash, dot segments, encoding, parameters, query, or fragment. |
| `title`, `description`, `imageAlt` | Nonempty, already trimmed NFC text; maximum 100, 320, and 200 Unicode code points. No HTML delimiters or Unicode control, format, or surrogate characters. |
| `imageUrl` | At most 1,024 characters; raw `https://` URL on the authorized draft domain or `assets.zoolandingpage.com.mx`, with no credentials, explicit port, query, fragment, whitespace, backslash, or control/format/surrogate characters. Host comparison is case-insensitive and exact. |

Entry IDs and paths must each be unique, including disabled records. A listing
cannot target a route with `auth.required: true`, a private route that resolves
to the same normalized path, or a source in `site.seo.redirects`. Explicit
`auth.required: false` is allowed. Image validation never fetches remote URLs.
Create/upsert validates before S3 or DynamoDB writes; publish revalidates the
integrity-checked stored package before changing a pointer. Invalid new input
returns the generic `invalid_catalog` error; an invalid stored package returns
`stored_package_invalid`. Accepted content is preserved without rewriting it.

### Publication snapshot

When the requested stored version declares `catalog`, `publishDraft` adds only
this metadata to that environment's published pointer:

```json
{
  "catalogRevision": {
    "schemaVersion": 1,
    "sequence": 2,
    "entriesSha256": "<64 lowercase hexadecimal characters>",
    "entryCount": 1
  }
}
```

The SHA-256 binds the validated stored `entries` array using UTF-8 JSON with
`sort_keys=True`, `separators=(",", ":")`, and `ensure_ascii=False`. Object key
order is irrelevant; array order remains significant. The snapshot's sequence
is the registry's expected revision plus one, including publication of an older
immutable version. The existing pointer's `versionId` and `prefix` locate that
exact package, so entries are not copied into registry metadata.

The snapshot and pointer are persisted in the same existing revision-conditional
DynamoDB write. A conflict commits neither. Empty entries produce a snapshot
with count zero; absent `catalog` produces the unchanged legacy pointer shape
without `catalogRevision`. Publishing TEST preserves both production pointers;
production updates its environment pointer and the existing legacy `published`
pointer. Request-supplied catalog or snapshot fields cannot replace the validated
stored declaration. Publication adds no public catalog read endpoint, table, IAM
grant, or extra S3 write. An enrolled source also receives a durable pending
handoff for a separate signed projection request, as described below.

### Scoped automatic projection and retry

`_project_published_catalog(registration, environment)` is a separate internal
replay primitive. `publishDraft` never calls it. For an enrolled source, the
publication response contains a pending handoff backed by the snapshot committed
with the pointer. The source's deployment workflow consumes that handoff in a
separate signed `reconcileCatalog` request. This keeps S3/projection latency and
retry budget outside publication: there is no projection read or write after
the pointer commit. Registration is derived from a validated private IAM grant
for the exact domain, scope, environment, and `publishDraft`; callers cannot
supply their own approval through the API. A source's declared IDs must be
approved before its pointer can be committed.

The initial code-owned enrollment contains exactly one TEST source:
`zoositioweb.com.mx`, entry ID `zoositioweb-com-mx`. It requires the source's real
existing scoped publish grant; the code-owned default never grants API access
or guesses a tenant, draft, or role. There is no implicit production enrollment
or corporate publisher hook. Projection only updates its source document; it
does not publish the corporate draft, so corporate publication cannot recurse.

A private grant may override this default with one of these closed variants:

```json
{"catalog": {"enabled": false}}
```

```json
{
  "catalog": {
    "enabled": true,
    "entryIds": ["example-site"],
    "environments": ["test"]
  }
}
```

These snippets are the optional field of a full six-key IAM grant, not public
site configuration or a request payload. `enabled` must be a boolean. Disabled
options contain only `enabled` and take precedence over code-owned enrollment.
Enabled options contain exactly these three fields, with one to 32 unique
canonical entry IDs and exactly the grant's own single stack environment.
Production requires its separately reviewed production grant and explicit
production options; TEST never enrolls production. Each public draft entry ID
may have only one enrolled owner within an environment. Malformed options fail
the whole authorization object closed. Existing six-key grants remain valid.

The scope bootstrap preserves existing optional enrollment verbatim and blocks
removal, ownership changes, type changes, or option changes before any write.
Its normal registry generator does not invent or activate catalog options;
intentional private enrollment changes require a separate reviewed operation.
An opt-out stops future publisher/replay writes; reader enrollment must also be
disabled when withdrawing an existing source from the public catalog.

The internal closed registration contains `sourceDomain`, `tenantId`, `draftId`,
and its approved `entryIds`. Those scope values come from the exact private
grant, rather than authored public JSON. Successful `publishDraft` responses
for enrolled sources include `catalogSync.status: pending`. That response is
fully validated before the pointer CAS. A pointer CAS conflict returns the
existing conflict response and never invokes the projector. Non-enrolled
publish responses remain unchanged. Every deployment client that publishes an
enrolled source must consume `pending`; an older client leaves a durable intent
for a later signed replay rather than silently synchronizing the catalog.

The same IAM endpoint accepts this closed retry body:

```json
{"action": "reconcileCatalog", "domain": "example.com", "environment": "test"}
```

Reconciliation requires the caller's exact existing `publishDraft` permission
plus effective enrollment. It adds no authorization action to the private grant
and grants no permission to edit another source or the corporate draft. The
request accepts no version, entry IDs, registration, or receipt. It resolves
the current publication afresh, returns its safe `catalogSync` status (`applied`,
`noop`, `legacy`, or `unpublished`), and
does not republish or rewrite source metadata/S3. An unsuccessful retry returns
HTTP 500 with fixed `catalog_projection_pending` and logs no exception details;
the durable snapshot remains. An IAM/SigV4 operator or source-owned post-deploy
job can retry that action with bounded backoff, including transport timeouts.
A source-owned workflow should treat exhaustion as catalog pending, never as a
reason to roll back a successfully published source. A future scheduled reconciler must enumerate only enrolled
sources and use those same exact grants. No scheduler or broadened operator
role is introduced in this increment.

The primitive strongly reads the source registry, verifies its scope and exact
`publishedEnvironments[environment]` pointer, reloads/revalidates that immutable
package, checks the stored snapshot's digest/count/sequence, and strongly reads
the source again before writing. It accepts no request-selected version, draft
pointer, production fallback for TEST, or unapproved entry ID.

One complete bounded source document is stored in the existing environment
table under `pk=CATALOG#<environment>` and
`sk=SOURCE#DRAFT#<canonical-domain>`. Its fields are `schemaVersion: 1`,
`sourceId: draft:<canonical-domain>`, `sourceDomain`, `environment`,
`catalogState`, `sequence`, `versionId`, `prefix`, `entriesSha256`, `entryCount`,
and the exact validated `entries`. The storage key, package prefix, and any
operational metadata are not a public response contract. No tenant, draft
authorization identity, or role is copied into the document.

The conditional PutItem permits only a missing item or a strictly higher
sequence. An identical replay is a no-op; equal sequence with different content
is a conflict; a newer existing projection wins. A rollback of a declared
catalog gets its new publication sequence. Publication failure and projection
failure remain independent, and projection never rewrites a source pointer or
S3 package.

`catalogState: declared` replaces the source's prior collection, including an
explicit empty collection or disabled records. If a previously adopted source
publishes a legacy package without `catalog`, the primitive writes a higher
`catalogState: legacy` tombstone with empty entries, using the current registry
revision as its sequence. Readers must restore that source's manual seed, if
one exists, and remove automatic entries without a seed. This prevents stale
automatic cards from surviving an older-package rollback. A never-adopted legacy
source remains a no-op. A missing published pointer is reported as unpublished;
it is never replaced with another environment's pointer.
For an already-adopted legacy pointer, an unrelated registry revision can cause
one newer tombstone write without changing visible entries. This conservative
barrier also covers republication of the same legacy version; second-resolution
timestamps cannot reliably distinguish those cases. Replays at an unchanged
registry revision remain no-ops.

The second read and projection PutItem are separate operations. A publication
after that read can briefly leave an older projection when no newer projection
has yet been written. Reconciliation resolves the latest pointer and advances
the document; the ordering condition prevents it from overwriting a newer
projection. Before a consumer is activated, its loader must verify the source's
current published pointer or this boundary must gain an independently approved
transactional condition. This primitive does not claim atomicity across source
publication and catalog projection, nor across different sources.

The checked-in Authoring policy already permits GetItem and PutItem on its
existing table, but deployed authority still needs verification before use.
Reader permissions, scheduled reconciliation, cache refresh, and consumer
deployment remain separate work. Likewise, live
canonical URL, public response, robots/noindex, and HTML checks are activation
prerequisites; this offline contract does not infer indexability from authored
static metadata or block TEST merely for its intentional noindex response.

The protected TEST workflow checks the authorization key parameter and Lambda
readiness, not the private authorization object's contents or a signed source
canary. Before deployment/activation, verify that private object's exact grants
without printing its contents, and run the approved signed source canary after
deployment. A green workflow alone does not establish catalog publish authority.

## Server-only feature descriptors

Server-only descriptors live at the domain root under `{domain}/server/`. Paths, kinds, and filenames are closed: unknown, nested, case-altered, percent-encoded, local-only, duplicate, or mismatched entries fail before S3 writes.

The four generic policy descriptors are schema-validated and must share the exact authorized `environment`, `tenantId`, `draftId`, and `domain` scope:

```text
{domain}/server/data-spaces.json
{domain}/server/commerce.json
{domain}/server/integration-bindings.json
{domain}/server/notification-policies.json
```

The closed TEST-only protected-feature descriptor is separate from those generic v1 policies:

```text
thehairnarrative.com/server/protected-feature-bindings-v2.json
```

It contains exactly the ten reviewed The Hair Narrative Journal binding fields, rejects unknown or omitted fields, and intentionally does not reuse or modify the grandfathered Zoosite auth registry. Config Authoring binds the package to the signed request's server scope, requires the descriptor's exact `domain=thehairnarrative.com` and `environment=test`, stores its immutable content hash in the version manifest, and repeats the same validation before publication. Its schema is byte-identical to the hub-owned canonical schema at SHA-256 `e2a3990fcd929377ef3dd8d4ffca411598ed410d8d1a0a7f1b0d61a51220c1ec`.

The Commerce descriptor matches the published Commerce consumer contract. Its
`payments` object requires `planChangePolicy` and `pausePolicy`; the legacy
`operatorPauses` and `proration` fields are rejected. Optional `taxPolicy` and
bounded `migrationPolicy` objects are accepted. Shipping may restrict delivery
with one to 50 unique uppercase two-letter `allowedCountries` values, and
tracked inventory requires inventory to be enabled. The code-owned admin
capability allowlist includes `subscription:migration:execute`. Draft upsert
applies these rules before storage, and publication applies them again before
moving a pointer, so an immutable package with the superseded Commerce shape
cannot be newly published.

Cross-repository Commerce schema parity is measured after normalizing line
endings to LF. The schema for this release is 9,978 bytes with SHA-256
`1F1B2934FBBF025ABC3C1CB7D70FAF2EAB4D856DFC7CCA6461E53037A4E3B6CE`;
the canonical hub and draft-template copies must match those normalized bytes
before this contract is promoted.

Legacy compatibility is closed, not an arbitrary JSON extension point. Only these canonical domain/file/SHA-256 triples are grandfathered:

| Domain | File | Canonical JSON SHA-256 |
| --- | --- | --- |
| `music.lynxpardelle.com` | `integrations.json` | `e92571c6f7f0661c3fb713f85739776d74a4f8a29783c5029578823af64ce401` |
| `pokeapi-demo.zoolandingpage.com.mx` | `integrations.json` | `8e3716d6041d9ff69760162fc1b9ac29e98c9f3e0f162908ab656fd6a7306145` |
| `zoositioweb.com.mx` | `auth-profile-registry.json` | `88f94c06c748375c85366ee46d15ce771573bc78669d183acd0efb6442a257fa` |

Those hashes were verified read-only on July 14, 2026 Central Time against the canonical hub files and every currently referenced test/production copy; no object body was retained in evidence. Any new or modified legacy descriptor fails closed and must migrate through a separately reviewed closed server-feature contract. Existing blogs need not migrate while their exact grandfathered bytes remain unchanged, and future blogs may use the generic path. The recursive secret/PII/provider-identifier scanner remains defense in depth and additionally rejects checksum-valid 18-digit CLABE and 12–19 digit Luhn PAN subsequences anywhere inside a string after normalizing spaces/hyphens, including paths, queries, labels, and nested values; length alone is not treated as proof. Drafts contain opaque identifiers and policy only. Credentials, tokens, bank/fiscal PII, provider resource identifiers, signed URLs, and secret values are rejected.

Test descriptors use provider mode `test`. Production descriptors use mode `live`, but any active integration, commerce, or notification policy is deliberately blocked by the code-owned `live_gate_unverified` guard until a later approved phase closes the live operational controls. Notification activation also fails closed unless each deterministic SMTP and recipient secret exists, is enabled, is not scheduled for deletion, and has the exact environment/tenant/draft ownership tags. Only `DescribeSecret` is permitted.

## Content hub package files

Content hub files are optional and live inside the normal draft package:

```text
{domain}/content-hubs/{hubId}/hub.json
{domain}/content-hubs/{hubId}/categories.json
{domain}/content-hubs/{hubId}/tags.json
{domain}/content-hubs/{hubId}/articles/{articleId}/metadata.json
```

Public `site-config.json.runtime.contentHubs` accepts at most four entries. Draft upsert rejects a fifth hub before any S3 or DynamoDB write, and publication revalidates the stored package through the same guard before moving a published pointer.

`hubId` and `articleId` must be lowercase safe ids. Content hub JSON is rejected when it contains credential-like or server-only field names such as `secret`, `token`, `credential`, `password`, `privateKey`, or `authorization`.

The Lambda stores a compact `contentHubs` index in site metadata so runtime readers can expose safe public hub metadata without scanning S3.

Example:

```json
{
  "aliases": ["example.com"],
  "environments": {
    "test": {
      "aliases": [
        "test.example.com",
        "test.example.zoolandingpage.com.mx"
      ]
    }
  }
}
```

## Manual smoke tests

The deployed API uses AWS IAM authorization. Unsigned requests should fail. Use GitHub Actions OIDC or a SigV4-capable AWS SDK client that relies on the standard credential provider chain and whose exact role ARN is allowed by the S3 authorization object. Never place an AWS secret access key or session token in command-line arguments.

Run the local handler tests before any authenticated smoke test:

```bash
python -m unittest discover -s tests -p "test_*.py"
```

## Payload layout

The Lambda stores JSON files under the same S3 structure used by the runtime reader:

```text
sites/{domain}/versions/{versionId}/
  {domain}/site-config.json
  {domain}/components.json
  {domain}/variables.json
  {domain}/angora-combos.json
  {domain}/i18n/{lang}.json
  {domain}/{pageId}/page-config.json
  {domain}/{pageId}/components.json
  {domain}/{pageId}/variables.json
  {domain}/{pageId}/angora-combos.json
  {domain}/{pageId}/i18n/{lang}.json
```

That layout is intentionally symmetrical with `drafts/{domain}/...` in the Angular workspace, which is served locally at `/drafts/...`. Shared domain-level variables, combos, and i18n act like shared components: they provide defaults for all pages and can be overridden per page.


## THN production promotion and reviewed activation

THN source promotion is separate from activation. The repository-scoped production
selection has exactly `schemaVersion`, `mode`, `sourceSha`, `sourceTree`,
`targetBaseSha`, and `mergeTree`; mode is `thn-source-only` and schema version is 1.
The verifier checks the current source branch, both native merge parents, event
before/after SHA, source tree and native merge tree. An absent, malformed or stale
production selector fails before credentials. A selected promotion runs mandatory
validation and omits AWS. Main-only source changes remain in the merged tree.

The TEST selector suppresses AWS only for the exact reviewed THN promotion. With
no TEST selector, the established automatic TEST merge/provenance path remains.
A present invalid TEST selector fails. Production never uses that fallback.

Manual activation requires the protected branch and a separate repository-scoped
selection with exactly `schemaVersion: 1`, `mode: thn-reviewed-activation`, `sha`,
`tree`, and `workflowSha256` (LF-normalized workflow bytes). This selection only
binds source and operation; it does not approve AWS changes. `review` retains a
native change set and reports its ARN and full inventory digest. `execute` must
consume that same ARN and explicitly approved digest, with a fresh baseline and
original/processed templates; it does not repackage or create another change set.

A source-only, skipped deploy or review-only successful TEST run is not release
provenance. Production requires the exact current TEST source and immutable
artifact from a successful TEST deploy plus its post-deploy verification. No TEST
account, QA writer mode or article data is copied to production.

The production descriptor schema accepts the closed pair
`environment=production` and `serviceBindingId=thn-journal-production-v2`; the
existing TEST pair remains unchanged. No extra public descriptor field or new
Lambda package member is introduced. Production uses canonical `production` in
this repository; other services may map their SAM `prod` value explicitly.

Production continues to require the exact merged TEST ancestry, a successful real
Deploy Test deploy/smoke and its immutable manifest, then reads the live TEST Lambda
ZIP. It publishes those identical bytes, never a new production build, and verifies
the TEST/production code checksums afterwards. Manual TEST packaging accepts SAM's
string or object CodeUri only for its exact bucket/current-run prefix and pins the
object version. The native preview retains the existing nonreplacement reviewer.

Activation remains blocked until the environment-specific private authorization
object exists and exact operator role ARNs/scopes are verified, including the
production owner binding and server descriptors. Authz configuration remains
read-only. Compare real templates, stack status, package versions, deploy role,
execution role/boundaries and authorization prerequisites using AWS CLI before any
credential run. No generic production deploy permission is inferred from a green
source-only check.

### Retained production preview authority and expiry

The protected production operation seals fresh live MAIN/TEST source, actual deployment/execution role identity and inline-policy hashes, and the native preview CreationTime. Execute is allowed for24hours from that native timestamp and repeats the authority checks at its mutation boundary. Authority tooling is transported and hashed separately from the unchanged trusted TEST Lambda ZIP. Current production execution-role identity is preserved. Newly attached managed policies or permissions boundaries require review before this closed role profile can activate.

An expired or abandoned preview is cleaned by a separately approved operator. Capture `aws cloudformation describe-change-set --stack-name <exact-owned-production-stack> --change-set-name <reviewed-native-arn> --include-property-values`; compare the exact StackId, ChangeSetId, owned name prefix `zoolanding-`, CreationTime, reviewed full native inventory and AVAILABLE execution state with the saved review. Then delete that same reviewed ARN using `aws cloudformation delete-change-set --stack-name <exact-owned-production-stack> --change-set-name <reviewed-native-arn>`. Record the approval, inspected inventory and deletion result privately. Production stack/resources retain their identities.
