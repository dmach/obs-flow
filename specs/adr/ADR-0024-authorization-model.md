---
id: ADR-0024
date: 2026-12-10
status: proposed
agreed_by: []
---

# ADR-0024: Authorization Model for the API and Web UI

## Context
The service knows who the user is (authentication via session or API token), but it must also grant access to individual operations (authorization).
Most API routes and web views accept anonymous requests for reading, but writing or accessing private data needs a system of permissions.

Constraints:
- Maintainer is a role on a project or package. It is not a property of a group. A group can be maintainer of some packages and not of others.
- Release work needs separate roles for staging, merging and releasing.
- Review configs ([ADR-0009](ADR-0009-creating-reviews-from-review-configs.md)) can assign reviews to a dynamic role, such as maintainer. The service must find the users behind that role.
- Git access control is encapsulated in a single component (ADR-0014 (Still not merged)). The API and web UI must use the same rules as git access.
- If a developer forgets to protect an endpoint, the endpoint must be closed, not open.

This ADR covers the API and the web UI.
ADR-0014 (Still not merged) covers git access.
The two ADRs complement each other.

## Decision
We chose role-based authorization.
Every endpoint declares its policy, and access is denied when no policy is declared.
One domain authorization component makes all decisions.

1. **Roles:**
   - **Admin** (global): assigns roles and configures any project.
   - **Maintainer** (per project or per package): maintains the content and acts on maintainer reviews.
   - **Staging manager** (per project): permissions to be defined.
   - **Release engineer** (per project): permissions to be defined.
   - **Release manager** (per project): permissions to be defined.
2. **Assignment:** Roles are assigned to users or to groups and stored in the service. A role assigned to a group applies to all its members.
3. **Hierarchy:** A role on a level also applies to the levels below it: global, then project, then package. The first implementation may support only roles assigned directly.
4. **Explicit policies:** Every API route and web view declares one policy: public, logged-in user, or a named permission on an object. Public read access must also be declared.
5. **Deny by default:** The service rejects requests to an endpoint without a policy. A test in CI fails for such an endpoint.
6. **One decision point:** Endpoints only declare policies. One domain authorization component checks them. The same component decides git access (ADR-0014 (Still not merged)) and finds the users behind dynamic roles in review configs.
7. **Reviews:** A user can act on a review only if the user is the assigned reviewer, is a member of the assigned group, or has the assigned role on the object. Overriding another user's review is out of scope.

## Consequences

**Positive:**
- An endpoint without a policy is closed.
- Policies are explicitly declared on each endpoint, while all authorization logic is centralized in a single component.
- The API, web UI and git use the same rules.
- Dynamic roles in review configs point to real users and groups.
- When a team changes, we only update group membership rather than modifying permissions on every project.

**Negative:**
- Every existing endpoint must declare a policy before the check is turned on.
- Five roles and a hierarchy are harder to understand than maintainers alone.
- Someone must manage role assignments and keep them up to date.

## Considered Options
- **Checks inside each endpoint or business function** - full control in each case.
  Rejected because the checks are spread over the code, the API and the web UI can differ, and a check is easy to forget.
- **Allow by default, protect selected endpoints** - less work.
  Rejected because a forgotten endpoint stays open. This is the current situation.
- **Django model permissions (`has_perm`, `django.contrib.auth` groups)** - built into Django.
  Rejected because they work per model type, not per project or package, and the project uses its own user and group models.

## Assumptions
- Five roles cover the known workflows. A new role needs a change to this ADR.
- Each project has a small number of role assignments (tens, not thousands). Large sets of users go into a group, and the group gets the role.
- Private and embargoed data are not designed yet.

Revisit this decision when private or embargoed projects are designed, when org namespaces are added, or when review overrides are designed.
