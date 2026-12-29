import click

from obs_flow_cli.types import PR_ID


@click.command(name="reopen")
@click.argument("pull_request_id", type=PR_ID)
@click.option("-m", "--message", required=True, help="The reason for reopening the review")
@click.option("--reviewer", required=True, help="The reviewer (user, @group, or role:<name>) to reopen on behalf of")
@click.option("--override", is_flag=True, help="Override someone else's review")
def cli(pull_request_id: str, message: str, reviewer: str, override: bool) -> None:
    """Reopen a declined pull request review."""

    from obs_flow_client import pr_review_reopen
    from obs_flow_common.messages import PRReviewReopenRequest

    from ..helpers import get_config, get_connection
    from ..output.review import ReviewRenderer

    if not message.strip():
        raise click.BadParameter("Message cannot be empty.", param_hint="--message")

    req = PRReviewReopenRequest(
        pull_request_id=pull_request_id,
        message=message,
        reviewer=reviewer,
        override=override,
    )
    with get_connection() as conn:
        res = pr_review_reopen(conn, req)

    config = get_config()

    renderer = ReviewRenderer(res.review)
    renderer.render(fmt=config.output, verbose=config.verbose)
