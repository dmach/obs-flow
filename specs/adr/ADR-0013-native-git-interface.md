---
id: ADR-0013
date: 2026-12-10
status: proposed
agreed_by: []
supersedes:  
superseded_by:  
---

# ADR-0013: Build Native Git Interface and Abandon Gitea

## Context
The new generation of the Open Build Service (OBS) requires a unified interface.
It also requires seamless integration with source code management.
In the previous iteration, we attempted to use Gitea as the Git backend and frontend.
However, this approach revealed fundamental architectural mismatches.
These mismatches complicated the distribution workflow and required extensive workarounds:

1. **Lack of Orchestration Layer:**
  - Gitea is designed around standard Git repositories and branches.
  - It lacks an orchestration layer to natively translate Git concepts into OBS-specific domain models (projects and packages).
2. **Lack of Transactional Merges:**
  - Managing a distribution requires transactional merges of multiple related pull requests across different packages.
  - These pull requests must be tested together and merged as a single atomic unit.
  - Gitea has no native concept of this.
3. **Embargoed Fixes Workflow:**
  - True private branches do not exist in Git.
  - Our workflow requires seamless support for embargoed fixes.
  - This means having a private PR with data in a restricted sibling repository.
  - The data is then moved to the public repository upon publication.
  - Gitea only supports privacy at the organization or repository level.
  - In the previous iteration, this forced us to use hidden organizations for embargoed workflows.
  - When an embargo was lifted, transitioning to a normal PR caused significant delays.
4. **UX Friction:**
  - Switching back and forth between the OBS Frontend and Gitea is a major pain point.
  - Furthermore, Gitea alone is missing essential distribution information.
  - This includes build results for projects and packages.
  - It also includes links to CVEs, Jira, and Bugzilla.

To achieve a unified experience, everything must be in one place under one service.
Therefore, we need a Git interface that natively understands OBS concepts.

## Decision
We chose to abandon Gitea and build a native, minimalistic, built-in Git interface directly integrated into the Open Build Service platform.

## Consequences
**Positive:**
- **Native Domain Mapping:** The forge will natively understand and map Git repositories to OBS projects and packages without a complex translation layer.
- **Native Transactional Merges:** Transactional merging of multiple PRs can be built directly into the service's core logic.
- **Seamless Embargo Workflow:** We can design the architecture to support embargoed fixes seamlessly using private pull requests and sibling repositories.
 - That would allow following standard processes until embargo date, then making the content public and releasing it without any delays.
- **Unified Interface:** Users have a single place for all actions, eliminating the need to switch between different tools and UIs.

**Negative:**
- **Development Effort:** Extra effort is required to build and maintain features we would get from Gitea.
- **Feature Parity:** We must re-implement Gitea features, mainly:
  - https and ssh access to repos
  - managing and forking git repos
  - code browsing
  - issues
  - pull requests
  - in-line code reviews/comments
  - diffs
- For comparison, all other features would have to be implemented in the service or another place anyway:
  - managing and listing projects and packages
  - pull requests reviews (especially group reviews)
  - direct and staging workflow
  - staging batches
  - staging batch reviews
  - pull request and staging batch immutable revisions (without that, everyone would have to compute the state)
  - transactional merges of related/staged pull requests
  - ACLs (incl. maintainers)
  - githooks to enforce ACLs, policies and data integrity
  - embargo workflow
  - diffs for embargo workflows (need special handling to avoid leaking the information)

## Considered Options
- **Use Gitea as is** - Follow what Fedora does with their Forgejo instance.
  Rejected because Fedora workflow is simpler and wouldn't fit our needs.
  There is also evidence that they are hitting Forgejo limitations, for example lack of private issues: https://forge.fedoraproject.org/forge/forge/issues/113
- **Port required changes to Gitea**
 Rejected because scope of Gitea differs from our requirements. Also, we'd increase our vendor lock-in.
- **Gitea with a Custom Integration Layer** - Continuing the previous iteration's approach of using Gitea alongside a massive integration service to map Git concepts to OBS projects/packages.
 Rejected because the integration layer is slow (relying on slow Gitea API), complex to maintain, and forces a fragmented user experience across different UIs.
- **Gitea with Hidden Organizations for Embargoes** - Continuing to use Gitea's organization-level privacy for embargoed fixes.
 Rejected because the workflow of moving code from a hidden organization to a public PR upon embargo lift causes unacceptable delays.
- **Gerrit Code Review** - Using Gerrit as the Git and review backend.
  Rejected because:
  - It does not natively map to OBS domain models (projects/packages).
  - While it supports grouping changes via "Topics", cross-repository submissions are not strictly atomic out of the box and typically require external CI/gating systems (e.g., Zuul).
  - Embargo workflows would rely on complex ACL rules rather than native sibling repositories, leading to maintenance friction.
  - Its patch-set based workflow and UI deviate significantly from standard Git forge experiences, introducing unnecessary friction for maintainers and contributors.
- **Gitaly as a Backend Engine** - Using GitLab's Gitaly as an RPC layer for Git operations.
  Rejected because:
  - Gitaly is purely a low-level Git RPC and storage engine, not a full Git forge. Its added value as a standalone backend is low relative to the operational overhead.
  - It does not terminate Git client wire protocols (HTTP/SSH), meaning we would still need to deploy, configure, or build gateway proxies (e.g., `gitlab-shell`, `gitlab-workhorse`).
  - Gitaly's internal gRPC contracts are tightly coupled to GitLab's release cycle, introducing high maintenance overhead for custom consumers.
  - It lacks built-in support for pull requests, code review UI, issue tracking, and high-level orchestration, leaving the bulk of forge application logic on us.
  - Simpler, embeddable alternatives exist (such as direct Git CLI invocations, `libgit2`/`pygit2`, or `gitoxide` over standard block storage) that avoid running and managing an external multi-process daemon.


## Assumptions
- The development team has the capacity to implement the necessary Git server infrastructure and a functional API and WebUI.
- The required Git interface features for OBS are a focused subset of a full forge, making a custom implementation feasible.
- Revisit this decision if the maintenance burden becomes too high, or if we cannot achieve satisfactory functionality.
