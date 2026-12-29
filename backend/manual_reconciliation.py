"""Settle a lost submission response only after explicit upstream verification."""
import logging
import time

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from . import agent_service, runtime_state
    from .app_config import get_state_store
    from .billing_service import create_credit_transaction
    from .notification_service import publish_account_change
    from .roles import is_super_admin_role
    from .schemas import AgentRun, ConfirmUndeliveredPayload, Shot, UserRecord
    from .state_store import RecordNotFoundError
except ImportError:  # pragma: no cover - flat container layout
    import agent_service, runtime_state
    from app_config import get_state_store
    from billing_service import create_credit_transaction
    from notification_service import publish_account_change
    from roles import is_super_admin_role
    from schemas import AgentRun, ConfirmUndeliveredPayload, Shot, UserRecord
    from state_store import RecordNotFoundError


logger = logging.getLogger("dreamina_backend")


def _validate_held_shot(run: AgentRun, shots: list[dict]) -> Shot:
    if run.creationMode != "single" or len(run.scenes) != 1 or len(shots) != 1:
        raise HTTPException(409, "任务镜头记录异常，不能核销")
    scene = run.scenes[0]
    shot = Shot(**shots[0])
    if (
        shot.id != scene.id or shot.accountId != scene.accountId or not shot.externalSubmissionUncertain
        or shot.externalStatus != "submission_uncertain" or shot.externalTaskId
        or shot.status != "waiting" or scene.status != "queued"
        or shot.videoUrl or shot.mediaUrls or scene.videoUrl or scene.mediaUrls
        or shot.novelImageParts or scene.officialQueue or run.finalVideoUrl
    ):
        raise HTTPException(409, "任务已有结果、外部编号或状态已变，请重新核对")
    return shot


def confirm_undelivered(run_id: str, payload: ConfirmUndeliveredPayload, admin: UserRecord) -> AgentRun:
    store = get_state_store()
    with runtime_state.run_state_lock(run_id):
        # BEGIN IMMEDIATE serializes the comparison and the debit reversal
        # across connections. Never base this decision on a cached run.
        with store.transaction() as connection:
            try:
                actor = UserRecord(**store.get_user(user_id=admin.id, connection=connection))
            except RecordNotFoundError as exc:
                raise HTTPException(403, "管理员账号不存在") from exc
            if not is_super_admin_role(actor.role) or actor.status != "active" or actor.tokenVersion != admin.tokenVersion:
                raise HTTPException(403, "超级管理员授权已失效")
            try:
                run = AgentRun(**store.get_agent_run(run_id, connection=connection))
            except RecordNotFoundError as exc:
                raise HTTPException(404, "任务不存在") from exc
            if (
                run.status != "failed" or run.stage not in {"manual_reconciliation", "manual_refunded"}
                or not run.creditChargedAt or run.creditCost != payload.expectedCreditCost
                or run.id in agent_service.generation_scheduler.active_run_ids()
            ):
                raise HTTPException(409, "仅可核对结果不确定且已扣费的任务")
            if len(run.scenes) != 1 or run.scenes[0].accountId != payload.expectedAccountId:
                raise HTTPException(409, "生成账号不匹配，请刷新后重新核对")
            ledger = {tx["type"]: tx for tx in store.list_credit_transactions(run_id=run.id, connection=connection)}
            debit = ledger.get("debit")
            if not debit or debit["userId"] != run.userId or debit["amount"] != -run.creditCost:
                raise HTTPException(409, "原扣费记录不匹配，未执行退款")
            refund = ledger.get("refund")
            if (
                run.stage == "manual_refunded" and run.creditRefundedAt and run.creditRefund == run.creditCost
                and refund and refund["userId"] == run.userId and refund["amount"] == run.creditCost
                and refund.get("manualReview", {}).get("reviewedUpdatedAt") == payload.expectedUpdatedAt
                and refund.get("manualReview", {}).get("accountId") == payload.expectedAccountId
            ):
                return run
            if (
                run.stage != "manual_reconciliation" or run.updatedAt != payload.expectedUpdatedAt
                or run.creditRefundedAt or run.creditRefund or refund
            ):
                raise HTTPException(409, "任务状态或退款记录已变，请刷新后核对")
            shot = _validate_held_shot(run, store.list_shots(run_id=run.id, connection=connection))
            owner = UserRecord(**store.get_user(user_id=run.userId, connection=connection))
            amount = -debit["amount"]
            transaction = create_credit_transaction(
                owner, "refund", amount, owner.creditBalance + amount,
                "人工核实未交付，原单积分已退回", run_id=run.id,
            )
            # The private evidence stays in the ledger JSON. User responses
            # serialize only the public CreditTransaction fields.
            audit = {
                "operatorId": actor.id, "reason": payload.reason, "debitId": debit["id"],
                "reviewedUpdatedAt": run.updatedAt, "accountId": shot.accountId,
            }
            shot.status = "failed"
            shot.externalStatus = "failed"
            shot.externalSubmissionUncertain = False
            shot.externalReconciliationState = "failed"
            shot.progress = 0
            shot.error = "经人工核实，原任务未交付，积分已退回。"
            run.stage = "manual_refunded"
            run.creditRefund = amount
            run.creditRefundedAt = run.updatedAt = time.time()
            agent_service.sync_run_from_shots(run, persist=False, shot_lookup={shot.id: shot})
            result = store.apply_credit_change(
                user_id=run.userId, amount=amount, connection=connection,
                transaction={**jsonable_encoder(transaction), "manualReview": audit},
                run=agent_service.agent_run_storage_payload(run), shots=[agent_service.shot_storage_payload(shot)],
            )
            if not result["applied"]:
                raise HTTPException(409, "退款记录已变，请刷新后核对")
            store.finish_agent_run_retry(run.id, connection=connection)

        if run.id in runtime_state.agent_runs:
            runtime_state.agent_runs[run.id] = run
            runtime_state.shots_db[shot.id] = shot
        logger.info("Reviewed undelivered run %s by %s, refund %s.", run.id, actor.id, transaction.id)
        agent_service.publish_run_event(agent_service.agent_run_storage_payload(run))
        publish_account_change(run.userId)
        return run
