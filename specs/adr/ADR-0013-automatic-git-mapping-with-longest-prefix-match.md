---
id: ADR-0013
date: 2026-12-14
status: proposed
agreed_by: []
---

# ADR-0013: Automatic Git Mapping with Longest Prefix Match and Smart Redirector

## Context
OBS packages integrated with Git traditionally store explicit repository URLs and branch names in package metadata (such as `<scmsync>` XML).
In `obs-flow`, routing currently relies on static `GitMapping` database records mapping `(owner, repo, branch)` to either a project or a package.
This creates significant operational friction and configuration entropy:
- **Configuration Entropy in `GitMapping`:** Static mappings require manual administration or fragile periodic scraping (`sync_gitea`), suffer from stale entries and bit rot, and inevitably desynchronize from actual forge and OBS repository states.
- Hardcoded URLs drift or break when forge domains migrate or repositories are reorganized.
- Multi-level OBS project hierarchies (`A:B:C`) do not map cleanly to 2-level Git forge namespaces (`org/repo`).
- Forcing a dedicated forge organization for every subproject causes severe repository sprawl, while forcing all packages into a single root organization creates permission and namespace collisions.
- Requiring the OBS backend (`bs_srcserver`) to probe candidate organizations dynamically introduces network latency, schema breakage, and repository hijacking vulnerabilities.

## Decision
We adopt an automated, convention-based resolution model managed by `obs-flow`, using a longest-prefix-match (LPM) cascade for OBS packages with an optional Smart Git HTTP Redirector for virtual HTTPS project URLs.

For an OBS package `PKG` within project `P1:P2:...:Pn`:

1. **Canonical Branch Reference (`obs/` Namespace) and The Three Branch Classes:**
   The target packaging branch is canonicalized under the `obs/` namespace using comma-separated project segments:
   `refs/heads/obs/P1,P2,...,Pn`
   *(e.g., `refs/heads/obs/openSUSE,infrastructure,MirrorCache`)*.
   This introduces **globally namespaced branches**: a branch ref has a universal, self-describing meaning across the entire forge.

   To guarantee deterministic wire protocol behavior across forks and upstream repositories, all Git branches fall into three formal classes:
   - **Regular Branches (`main`, `master`, `dev`, `testing`, `feature/*`):** Standard Git branches. They are completely unbound from OBS; pushing to them never triggers OBS package builds or creates OBS revisions.
   - **Passive Branches (`obs/...` in Non-Matching / Fork Repositories):** An `obs/` packaging branch hosted in a repository whose organization prefix does not match the branch's project namespace (e.g., `obs/openSUSE,Factory` residing inside developer fork `alice/ripgrep.git`). These branches are dormant with respect to OBS: developers can safely clone, inspect, cherry-pick, or rebase upstream packaging code in personal forks without accidentally triggering official production builds.
   - **Active Branches (`obs/...` in Matching Authoritative Repositories):** An `obs/` packaging branch hosted within its matching authoritative organization as resolved by Longest Prefix Match (Rule 2). Pushing to an active branch engages backend synchronization: it validates maintainer permissions, updates OBS CAS source trees, and triggers an official OBS build revision.

2. **Longest Prefix Match (LPM):**
   The authoritative forge repository is resolved by evaluating candidate forge organizations from longest to shortest prefix:
   `P1-P2-...-Pn/PKG`, `P1-P2-...-Pn-1/PKG`, down to `P1/PKG`.
   The longest existing organization hosting the repository and canonical packaging branch is authoritative.

3. **Personal User Projects (`home:` Namespace):**
   For personal development projects matching `home:<user>:...`, the `home:` prefix is stripped and candidate evaluation terminates at the user's personal account (`<user>/PKG.git`).

4. **Security Guard (Organization Creation Control and Dedicated Organizations for Critical Projects):**
   To prevent inverted repository shadowing (where an attacker creates a more specific sub-organization to hijack a package), self-service organization creation on the Git forge is disabled; organization creation is strictly restricted to authenticated users who possess write or maintainer permissions for the corresponding project segment in OBS.
   Furthermore, because shadowing attacks are mathematically possible only on subprojects hosted in shorter-prefix parent fallback organizations, critical distribution projects (such as `openSUSE:Factory`) must be mapped directly to their own dedicated, fully-specified forge organization (e.g., `openSUSE-Factory`). When a project's repository resides in its exact maximum-depth organization, no longer prefix can exist, completely immunizing the project against shadowing attacks.

5. **Smart Git HTTP Redirector (Optional HTTPS Helper Component):**
   The Smart Git HTTP Redirector is an **optional helper component for HTTPS traffic only** (SSH does not support HTTP-style redirection). The core convention and Longest Prefix Match resolution function fully without it by targeting authoritative organization paths directly (`<resolved-org>/<package>.git`).
   When deployed, the redirector provides ergonomic convenience and decoupling: OBS package metadata (`_meta`) can store canonical virtual URLs retaining native project delimiters:
   `<scmsync>https://<forge-host>/<project>/<package>.git#obs/<project-commas></scmsync>`
   The redirector intercepts incoming HTTPS Git requests and responds with an `HTTP 307 Temporary Redirect` to the resolved authoritative organization path (`<resolved-org>/<package>.git`).
   This allows the OBS backend (`bs_srcserver`), build workers, and package branching (`osc branch`) to operate standard Git clones and pulls via native project URLs without requiring modifications to OBS core schema or APIs, while remaining strictly optional—clients using direct resolved paths (via HTTPS or SSH) bypass the redirector entirely.

6. **Shadowing Guard (Enforcement Mechanism Deferred):**
   If a push or PR targets a parent or shorter-prefix repository while a longer-matching authoritative repository exists, the event is strictly non-authoritative and will not trigger OBS package synchronization or builds.
   This document establishes the non-authoritative invariant, but deliberately defers the specific enforcement mechanism (e.g., synchronous Git wire-level rejection via a `pre-receive` hook versus asynchronous PR/commit status check blocking) to a follow-up ADR.

7. **Exclusive `obs-flow` Scope:**
   `obs-flow` strictly manages packages whose `<scmsync>` metadata adheres to the canonical convention. Legacy packages using arbitrary custom URLs or legacy source services remain outside `obs-flow`'s management boundary and must be migrated or handled via traditional OBS tooling (`osc`).

8. **Elimination of `GitMapping` Configuration Entropy:**
   Because `obs-flow` strictly limits its scope to packages adhering to the automatic convention (Rule 7), static `GitMapping` database tables are completely eliminated for package management. Package identity, webhook routing, and PR targets are computed deterministically on the fly from the Git ref and repository path, eliminating database drift and manual maintenance overhead.

9. **Branch Aliases and Client Ergonomics:**
   To preserve developer ergonomics, a separate document will specify alias resolution mechanisms (e.g., human-friendly shortcuts like `factory` or `leap-16.0`). These aliases may be resolved client-side via the `flow` CLI and Git helpers or expanded server-side by the Smart Redirector, while the canonical `obs/P1,P2,...,Pn` notation remains the authoritative contract for OBS synchronization.

10. **Architectural Decoupling (Forge & Synchronization Agnostic):**
    This specification establishes domain addressing, branch naming, and namespace resolution contracts. It is deliberately decoupled from:
    - **Underlying Git Forge Engine:** The mapping rules and branch conventions operate identically whether repositories are hosted on an off-the-shelf forge (e.g., Gitea, Forgejo, GitHub) or an internal/custom Git data plane.
    - **Synchronization Timing (Synchronous vs. Asynchronous):** The routing model functions independently of whether OBS backend synchronization is performed synchronously (e.g., via wire-level `pre-receive` hooks) or asynchronously (e.g., via post-receive triggers, webhooks, or background workers). References to `<scmsync>` triggers in examples illustrate one integration path; the routing and branch contract remains authoritative across both paradigms.

### Concrete Example
For project `openSUSE:infrastructure:MirrorCache` and package `mirrorcache-backend`:
- **Canonical Branch:** `refs/heads/obs/openSUSE,infrastructure,MirrorCache`
- **Candidate Organizations:**
  1. `openSUSE-infrastructure-MirrorCache`
  2. `openSUSE-infrastructure`
  3. `openSUSE`
- If `openSUSE-infrastructure/mirrorcache-backend.git` exists, it wins over `openSUSE/mirrorcache-backend.git`.
- In `openSUSE-infrastructure/mirrorcache-backend.git`, the branch `refs/heads/obs/openSUSE,infrastructure,MirrorCache` is **active**; pushes validate permissions and trigger OBS package builds.
- A clone or fetch to:
  `GET /openSUSE:infrastructure:MirrorCache/mirrorcache-backend.git/info/refs`
  is redirected via HTTP 307 to:
  `https://src.opensuse.org/openSUSE-infrastructure/mirrorcache-backend.git/info/refs`
- In `openSUSE/mirrorcache-backend.git`, the branch is **passive**: pushes targeting this branch do not trigger synchronization because `openSUSE-infrastructure` is authoritative; notification or rejection is handled according to the deferred enforcement policy.

## Consequences

**Positive:**
- Eliminates manual URL configuration and drift across thousands of distro packages.
- Teams share root organizations by default and spin off sub-organizations only when autonomous permissions are required.
- Prevents repository shadowing and hijacking by locking forge organization creation to OBS project maintainer ACLs.
- Zero modifications required for OBS core: `bs_srcserver` needs no schema changes, no speculative probing, and no custom query parameters.
- Rebuilds, package branching (`osc branch`), and manual source service runs work seamlessly via standard HTTP redirects.
- Standard Git workflow branches (`main`, `dev`) remain untangled from OBS packaging branches as **regular branches**.
- Establishes globally namespaced packaging branches (`obs/...`) that are universally self-describing, portable across forks, and unambiguous in Pull Requests.
- Introduces three formal branch classes (**Regular**, **Passive**, and **Active**), preventing accidental production builds when developers fork or stage upstream packaging branches.
- Eliminates static `GitMapping` database tables and their associated configuration entropy in `obs-flow`, moving to convention-based project/package resolution.

**Negative:**
- If virtual project HTTPS URLs are used, requires deploying a lightweight Smart HTTP Redirector at the Git forge ingress.
- Forge organization creation must be restricted and gated through OBS project maintainer permissions.
- Legacy packages with non-standard Git configurations must be migrated before being managed through `obs-flow`.

## Considered Options

- **Targeted `&org=` Parameter in OBS Core** - Proposed passing the resolved organization directly in the trigger API call.
  Rejected because it fails to support autonomous OBS rebuilds, breaks `osc branch`, and requires extensive modifications to OBS backend source controllers.
- **Dynamic Probing Inside OBS Core (`bs_srcserver`)** - Evaluates candidate URLs on the fly inside OBS.
  Rejected because speculative network probing slows source server workers, breaks schema validators, and introduces security vulnerabilities.
- **Rewriting Package `_meta` XML on Every Sync** - Has `obs-flow` rewrite `<scmsync>` before triggering sync.
  Rejected due to revision churn, metadata locking conflicts, and unnecessary round-trips.
- **Raw Project Names in Git Branches** - Uses `refs/heads/P1,P2,...,Pn` without a namespace.
  Rejected due to collisions with standard Git branches (e.g., `Factory`, `dev`, `release`).
- **Silent Noop on Shadowed Pushes** - Silently ignores pushes to shadowed repositories.
  Rejected because it breaks developer experience by returning `exit code 0` without triggering builds or providing feedback.

## Assumptions
- The Git forge supports HTTP redirects (`301`/`307`) for Git smart HTTP traffic (when the optional Smart Redirector is deployed for virtual HTTPS URLs).
- Forge organization creation can be disabled for general users and automated via OBS maintainer ACL verification.
- Internal organization names map colons to single hyphens (`-`) and literal project hyphens are doubled (`--`) to ensure deterministic, collision-free decoding.
- Repository provisioning and lifecycle (how repos are created) is managed independently and is out of scope for this decision.
- Branch alias definitions and client ergonomic shortcuts are out of scope for this foundational ADR and will be defined in a separate specification.
- The specific enforcement mechanism for shadowed pushes (wire-level hook rejection vs. PR status blocking) will be decided in a dedicated follow-up ADR.
