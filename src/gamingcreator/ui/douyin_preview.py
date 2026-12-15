"""Internal offline checks only. Not registered as a route or a publishing target."""

from gamingcreator.application.douyin_contract import Binding
from gamingcreator.application.enterprise import check_brand, publish_blockers
from gamingcreator.ui import package_reviews
from gamingcreator.ui.creation_jobs import CreationJobs


def package_binding(
    jobs: CreationJobs,
    project_id: str,
    package_job_id: str,
    review_token: str,
    *,
    app_binding: str,
    account_binding: str,
    private_status: int,
) -> Binding:
    """Read a verified derivative and an explicit current approval, never a parent video.

    The two account-related parameters are synthetic SHA-256 fingerprints, not grants.
    A fresh snapshot must be taken for each phase. No preview implies permission to send.
    """
    with jobs.root_writer():
        directory = jobs.directory(package_job_id)
        state = jobs.read(directory / "status.json")
        if (
            state.get("projectId") != project_id
            or state.get("kind") != "package"
            or state.get("status") != "completed"
            or state.get("jobId") != package_job_id
        ):
            raise ValueError("请指定本项目已完成的发布包。")
        # Directly verify finished artifacts; never invoke crash recovery on pending work.
        package = jobs.verify(directory, state)["package"]
        if package["profile"]["Platform"] != "douyin":
            raise ValueError("请选择抖音平台包。")
        if package["localChecks"] != "pass" or package["publicationEligibility"] != "unverified":
            raise ValueError("本地校验未通过或此包已禁止发布。")
        files = package["artifacts"]
        identity = {
            "projectId": project_id,
            "packageJobId": package_job_id,
            "packageReceiptSha256": state["resultReceiptSha256"],
            "archiveSha256": files["package.zip"]["sha256"],
        }
        team = jobs.team(project_id)
        record = package_reviews.load(jobs, project_id, package_job_id, identity)
        if not team or team["reviewRequired"] is not True or not record:
            raise ValueError("离线核对需要本机团队开启审核并明确批准当前包。")
        if review_token != package_reviews.fingerprint([identity, team, record]):
            raise ValueError("审核或发布包已变化，请重新核对。")
        blockers = publish_blockers(
            team, record, check_brand(team, jobs._package_texts(package_job_id))
        )
        if blockers:
            raise ValueError(blockers[0])
        video = files["video.mp4"]
        facts = package["validation"]["facts"]
        if type(facts["sizeBytes"]) is not int or facts["sizeBytes"] != video["sizeBytes"]:
            raise ValueError("平台包视频实际大小与检测记录不一致。")
        text_digest = package_reviews.fingerprint(
            {name: files[name]["sha256"] for name in ("title.txt", "description.txt", "tags.json")}
        )
        return Binding(
            project_id,
            package_job_id,
            identity["packageReceiptSha256"],
            identity["archiveSha256"],
            video["sha256"],
            video["sizeBytes"],
            facts["frames"],
            facts["fps"]["numerator"],
            facts["fps"]["denominator"],
            review_token,
            app_binding,
            account_binding,
            text_digest,
            private_status,
        )
