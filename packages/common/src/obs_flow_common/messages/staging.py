import msgspec

from obs_flow_common.messages.core import UserDTO
from obs_flow_common.messages.reviews import ReviewDetail


class StagingResponse(msgspec.Struct):
    """Details of a staging batch, used for detail views and creation/edit responses."""

    id: int
    state: str
    creator: UserDTO | None = None
    title: str | None = None
    target_project: str | None = None
    pull_requests: list[str] = []
    embargo_date: str | None = None
    release_date: str | None = None
    latest_revision: int | None = None
    fingerprint: str | None = None
    is_draft: bool = False


# Aliases for backward compatibility
StagingDetail = StagingResponse
StagingCreateResponse = StagingResponse
StagingEditResponse = StagingResponse


class StagingReadyForReviewRequest(msgspec.Struct):
    """Request to mark staging batches' latest revisions as ready for review."""

    staging_ids: list[int]


class StagingReadyForReviewResponse(msgspec.Struct):
    """Response containing updated staging batch details after marking ready for review."""

    staging_batches: list[StagingDetail]


class StagingConvertToDraftRequest(msgspec.Struct):
    """Request to convert staging batches' latest revisions to draft mode."""

    staging_ids: list[int]


class StagingConvertToDraftResponse(msgspec.Struct):
    """Response containing updated staging batch details after converting to draft."""

    staging_batches: list[StagingDetail]


class StagingMergeRequest(msgspec.Struct):
    """Request to merge staging batches."""

    staging_ids: list[int]


class StagingMergeResponse(msgspec.Struct):
    """Response containing updated staging batch details after merging."""

    staging_batches: list[StagingDetail]


class StagingCreateRequest(msgspec.Struct):
    """Request to create a new staging batch."""

    project: str
    title: str | None = None
    embargo_date: str | None = None
    release_date: str | None = None


class StagingEditRequest(msgspec.Struct):
    """Request to edit an existing staging batch."""

    id: int
    title: str | None = None
    embargo_date: str | None = None
    release_date: str | None = None


class StagingUpdatePullRequestsResponse(msgspec.Struct):
    """Response containing the updated list of pull requests in the staging batch."""

    id: int
    pull_requests: list[str]


# Aliases for backward compatibility
StagingAddResponse = StagingUpdatePullRequestsResponse
StagingRemoveResponse = StagingUpdatePullRequestsResponse


class StagingAddRequest(msgspec.Struct):
    """Request to add pull requests to a staging batch."""

    id: int
    pull_request_ids: list[str]
    allow_duplicates: bool = False


class StagingRemoveRequest(msgspec.Struct):
    """Request to remove pull requests from a staging batch."""

    id: int
    pull_request_ids: list[str]


# =====================================================================
# Staging Review Models
# =====================================================================


class StagingReviewShowRequest(msgspec.Struct):
    """Request to show review details for a staging batch."""

    staging_id: int
    reviewer: str | None = None


class StagingReviewShowResponse(msgspec.Struct):
    """Response containing review details for a staging batch."""

    staging_id: int
    reviews: list[ReviewDetail]


class StagingReviewActionResponse(msgspec.Struct):
    """Unified response containing the updated review state after an action on a staging batch."""

    staging_id: int
    review: ReviewDetail


class StagingReviewApproveRequest(msgspec.Struct):
    """Request to approve a staging batch review."""

    staging_id: int
    reviewer: str
    override: bool = False


class StagingReviewDeclineRequest(msgspec.Struct):
    """Request to decline a staging batch review."""

    staging_id: int
    message: str
    reviewer: str
    override: bool = False


class StagingReviewNeedInfoRequest(msgspec.Struct):
    """Request to put a staging batch review in needinfo state."""

    staging_id: int
    message: str
    reviewer: str
    override: bool = False


class StagingReviewClearNeedInfoRequest(msgspec.Struct):
    """Request to clear needinfo state on a staging batch.

    ``reviewer`` targets a single review entry; ``None`` clears all needinfo reviews.
    """

    staging_id: int
    message: str
    reviewer: str | None = None
    override: bool = False


class StagingReviewReopenRequest(msgspec.Struct):
    """Request to reopen a declined staging batch review."""

    staging_id: int
    message: str
    reviewer: str
    override: bool = False
