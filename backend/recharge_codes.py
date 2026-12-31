"""Issue, redeem and revoke one-time credit codes fulfilled by the shop."""
import hashlib
import re
import secrets
import time
from decimal import Decimal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, SecretStr

try:
    from .app_config import get_state_store
    from .deps import revalidate_admin, revalidate_session
    from .billing import FIRST_TRIAL_PACKAGE_ID, BillingOverview, CreditTransaction, RechargePrice
    from .billing_service import (
        build_billing_overview, create_credit_transaction, find_assigned_trial_checkout,
        get_recharge_package, user_has_purchased_package,
    )
    from .schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    from app_config import get_state_store
    from deps import revalidate_admin, revalidate_session
    from billing import FIRST_TRIAL_PACKAGE_ID, BillingOverview, CreditTransaction, RechargePrice
    from billing_service import (
        build_billing_overview, create_credit_transaction, find_assigned_trial_checkout,
        get_recharge_package, user_has_purchased_package,
    )
    from schemas import UserRecord


class RechargeCodeInput(BaseModel):
    code: SecretStr


class RechargeCodeBatchInput(BaseModel):
    packageId: str = Field(max_length=80)
    quantity: int = Field(ge=1, le=200, strict=True)
    credits: int = Field(gt=0, strict=True)
    priceCny: RechargePrice


class RechargeCodeResult(BaseModel):
    billing: BillingOverview
    transaction: CreditTransaction
    alreadyRedeemed: bool


class FirstTrialCheckout(BaseModel):
    productUrl: str
    purchasePass: str
    credits: int
    priceFen: int


def _code_digest(code: str) -> str:
    normalized = code.strip().upper()
    if not re.fullmatch(r"DS-[0-9A-F]{32}", normalized):
        raise HTTPException(status_code=400, detail="兑换码格式不正确，请完整复制订单中的兑换码")
    return hashlib.sha256(normalized.encode("ascii")).hexdigest()


def _issue_codes(connection, package, quantity: int, admin: UserRecord):
    batch_id = secrets.token_hex(12)
    codes = [(secrets.token_hex(12), f"DS-{secrets.token_hex(16).upper()}") for _ in range(quantity)]
    connection.execute(
        """INSERT INTO recharge_code_batches
           (id, package_id, package_label, credits, price_fen, created_at, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (batch_id, package.id, package.label, package.credits, round(package.priceCny * 100), time.time(), admin.id),
    )
    connection.executemany(
        "INSERT INTO recharge_codes (id, batch_id, code_digest) VALUES (?, ?, ?)",
        ((code_id, batch_id, _code_digest(code)) for code_id, code in codes),
    )
    return batch_id, codes


def create_recharge_code_batch(payload: RechargeCodeBatchInput, admin: UserRecord) -> dict:
    store = get_state_store()
    with store.transaction() as connection:
        revalidate_admin(store, admin, connection, super_admin=True)
        package = get_recharge_package(payload.packageId, connection=connection)
        price = Decimal(str(package.priceCny))
        if package.credits != payload.credits or price != payload.priceCny:
            raise HTTPException(status_code=409, detail="套餐售价或积分已更新，请刷新后台并核对小铺商品")
        batch_id, codes = _issue_codes(connection, package, payload.quantity, admin)
    return {"id": batch_id, "codes": [code for _, code in codes]}


def get_first_trial_checkout(user: UserRecord) -> FirstTrialCheckout:
    if user.status != "active":
        raise HTTPException(status_code=403, detail="当前账号无法查看旧首充名额")
    with get_state_store().connection() as connection:
        slot = find_assigned_trial_checkout(connection, user.id)
        if slot is None or user_has_purchased_package(user, FIRST_TRIAL_PACKAGE_ID, connection=connection):
            raise HTTPException(status_code=409, detail="当前账号没有可用的旧首充名额")
        return FirstTrialCheckout(
            productUrl=slot["product_url"], purchasePass=slot["purchase_pass"],
            credits=slot["credits"], priceFen=slot["price_fen"],
        )


def list_recharge_code_batches() -> list[dict]:
    with get_state_store().connection() as connection:
        rows = connection.execute(
            """SELECT batch.id, batch.package_label AS packageLabel, batch.credits,
                      batch.price_fen AS priceFen, batch.created_at AS createdAt,
                      COUNT(*) AS quantity, COUNT(code.redeemed_at) AS redeemed,
                      COUNT(code.revoked_at) AS revoked
               FROM (SELECT * FROM recharge_code_batches ORDER BY created_at DESC LIMIT 100) batch
               JOIN recharge_codes code ON code.batch_id = batch.id
               GROUP BY batch.id
               ORDER BY batch.created_at DESC"""
        ).fetchall()
    return [dict(row) for row in rows]


def _lookup_code(connection, digest: str):
    row = connection.execute(
        """SELECT code.id, code.batch_id, code.redeemed_at, code.redeemed_by, code.revoked_at,
                  batch.package_id, batch.package_label, batch.credits, batch.price_fen
           FROM recharge_codes code JOIN recharge_code_batches batch ON batch.id = code.batch_id
           WHERE code.code_digest = ?""",
        (digest,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="兑换码不存在，请核对订单中的内容")
    return row


def _code_details(row) -> dict:
    return {
        "id": row["id"],
        "batchId": row["batch_id"],
        "packageLabel": row["package_label"],
        "credits": row["credits"],
        "priceFen": row["price_fen"],
        "redeemedAt": row["redeemed_at"],
        "redeemedBy": row["redeemed_by"],
        "revokedAt": row["revoked_at"],
    }


def inspect_recharge_code(payload: RechargeCodeInput) -> dict:
    digest = _code_digest(payload.code.get_secret_value())
    with get_state_store().connection() as connection:
        return _code_details(_lookup_code(connection, digest))


def revoke_recharge_code(payload: RechargeCodeInput, admin: UserRecord) -> dict:
    digest = _code_digest(payload.code.get_secret_value())
    store = get_state_store()
    with store.transaction() as connection:
        revalidate_admin(store, admin, connection, super_admin=True)
        row = _lookup_code(connection, digest)
        if row["redeemed_at"] is not None:
            raise HTTPException(status_code=409, detail="兑换码已使用，请核对积分流水后处理售后")
        if row["revoked_at"] is None:
            connection.execute(
                "UPDATE recharge_codes SET revoked_at = ?, revoked_by = ? WHERE id = ?",
                (time.time(), admin.id, row["id"]),
            )
        return _code_details(_lookup_code(connection, digest))


def redeem_recharge_code(payload: RechargeCodeInput, current_user: UserRecord) -> RechargeCodeResult:
    digest = _code_digest(payload.code.get_secret_value())
    store = get_state_store()
    with store.transaction() as connection:
        user = revalidate_session(store, current_user, connection)
        code = _lookup_code(connection, digest)
        if code["revoked_at"] is not None:
            raise HTTPException(status_code=409, detail="兑换码已作废，请联系店铺客服")
        if code["redeemed_by"] is not None and code["redeemed_by"] != current_user.id:
            raise HTTPException(status_code=409, detail="兑换码已使用")

        if code["package_id"] == FIRST_TRIAL_PACKAGE_ID:
            slot = connection.execute(
                "SELECT user_id FROM first_trial_checkout_slots WHERE code_id = ?", (code["id"],),
            ).fetchone()
            if slot is None or slot["user_id"] != user.id:
                raise HTTPException(status_code=409, detail="请用领取此首充名额的账号兑换")
            if code["redeemed_at"] is None and user_has_purchased_package(user, FIRST_TRIAL_PACKAGE_ID, connection=connection):
                raise HTTPException(status_code=409, detail="当前账号已使用过首充体验，请联系客服核对订单")
        price_cny = code["price_fen"] / 100
        credits = code["credits"]
        transaction = create_credit_transaction(
            user,
            "recharge",
            credits,
            user.creditBalance + credits,
            f"兑换码到账 · {code['package_label']} · {credits} 积分",
            package_id=code["package_id"],
            run_id=f"recharge-code:{code['id']}",
            price_cny=price_cny,
        )
        result = store.apply_credit_change(
            user_id=user.id,
            amount=credits,
            transaction=jsonable_encoder(transaction),
            user_updates={
                "rechargeCount": user.rechargeCount + 1,
                "lifetimeRechargeCny": round(user.lifetimeRechargeCny + price_cny, 2),
            },
            connection=connection,
        )
        if result["applied"]:
            connection.execute(
                "UPDATE recharge_codes SET redeemed_at = ?, redeemed_by = ? WHERE id = ?",
                (time.time(), user.id, code["id"]),
            )
    refreshed_user = UserRecord(**store.get_user(user_id=current_user.id))
    return RechargeCodeResult(
        billing=build_billing_overview(refreshed_user),
        transaction=CreditTransaction(**result["transaction"]),
        alreadyRedeemed=not result["applied"],
    )
