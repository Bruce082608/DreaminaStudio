package xyz.dreaminastudio.feature.profile

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioGroupScope
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioSectionTitle
import xyz.dreaminastudio.core.model.BillingOverview
import xyz.dreaminastudio.core.model.CreditTransaction
import xyz.dreaminastudio.core.model.FirstTrialCheckout
import xyz.dreaminastudio.core.model.RechargePackage
import xyz.dreaminastudio.core.model.ServerConfig

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CreditsAndRedeemSheet(
    uiState: ProfileCenterUiState,
    onRefresh: () -> Unit,
    onRedeemCode: (String) -> Unit,
    onCheckoutFirstTrial: () -> Unit,
    onClearFirstTrialCheckout: () -> Unit,
    onShowMessage: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val billing = uiState.billing
    val balance = billing?.balance ?: uiState.user.creditBalance
    var redeemInput by rememberSaveable { mutableStateOf("") }
    var localError by remember { mutableStateOf<String?>(null) }

    val checkout = uiState.firstTrialCheckout
    LaunchedEffect(checkout) {
        if (checkout != null && checkout.productUrl.isNotBlank()) {
            val resolved = uiState.serverConfig.resolveUrl(checkout.productUrl)
            openExternalUrl(context, resolved)
        }
    }

    val redeem = {
        val normalized = ProfileFormatters.normalizeRedeemCode(redeemInput)
        if (!ProfileFormatters.isValidRedeemCode(normalized)) {
            localError = "请输入有效的兑换码（例如 DS-XXXX-XXXX）"
        } else {
            redeemInput = normalized
            onRedeemCode(normalized)
        }
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "积分与兑换",
        action = {
            if (uiState.isRefreshing) {
                CircularProgressIndicator(Modifier.padding(13.dp).size(18.dp), strokeWidth = 2.dp, color = colors.muted)
            } else {
                StudioRoundButton(StudioIcons.Refresh, "刷新积分明细", onRefresh, container = colors.sheet)
            }
        },
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().heightIn(max = 620.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            StudioGroup {
                item {
                    Row(
                        Modifier.fillMaxWidth().padding(start = 12.6.dp, end = 15.dp, top = 14.dp, bottom = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("可用积分", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge, color = colors.ink)
                        Text(
                            ProfileFormatters.formatCredits(balance),
                            style = MaterialTheme.typography.headlineMedium.copy(fontFeatureSettings = "tnum"), color = colors.ink,
                        )
                    }
                }
            }

            SheetInlineFeedback(bannerMessage = uiState.bannerMessage, errorMessage = localError ?: uiState.errorMessage)

            if (billing?.firstTrialCheckoutAvailable == true) {
                FirstTrialCard(
                    checkout = checkout,
                    isLoading = uiState.isCheckingOutTrial,
                    onCheckout = onCheckoutFirstTrial,
                    onOpenCheckoutUrl = { url -> openExternalUrl(context, uiState.serverConfig.resolveUrl(url)) },
                    onCopyPass = { pass ->
                        if (copyToClipboard(context, "Purchase Pass", pass)) {
                            onShowMessage("已复制首单口令：$pass")
                        }
                    },
                    onClearCheckout = onClearFirstTrialCheckout,
                )
            }

            val packages = billing?.packages.orEmpty().filter { it.enabled }
            if (packages.isNotEmpty()) {
                Column {
                    SheetHeading("充值")
                    StudioGroup {
                        packages.forEach { pkg ->
                            packageRow(
                                pkg = pkg,
                                billing = billing,
                                serverConfig = uiState.serverConfig,
                                onOpenUrl = { url -> if (!openExternalUrl(context, url)) onShowMessage("无法打开购买链接") },
                                onMissingUrl = { onShowMessage("该套餐暂未配置线上支付链接，可使用兑换码充值") },
                            )
                        }
                    }
                }
            }

            Column {
                SheetHeading("兑换码")
                DreaminaTextField(
                    value = redeemInput,
                    onValueChange = {
                        redeemInput = it
                        localError = null
                    },
                    label = "输入兑换码",
                    placeholder = "DS-XXXX-XXXX",
                    keyboardOptions = KeyboardOptions(
                        capitalization = KeyboardCapitalization.Characters,
                        imeAction = ImeAction.Done,
                    ),
                    keyboardActions = KeyboardActions(onDone = { redeem() }),
                )
                StudioPillButton(
                    if (uiState.isRedeeming) "兑换中…" else "兑换",
                    { redeem() },
                    Modifier.fillMaxWidth().padding(top = 10.dp),
                    enabled = !uiState.isRedeeming && redeemInput.isNotBlank(),
                )
                if (billing != null && !billing.redeemRechargeEnabled) {
                    SheetHint("如果服务端没有开放自助兑换，请联系管理员充值。")
                }
            }

            Column {
                SheetHeading("积分明细")
                val transactions = billing?.transactions.orEmpty()
                StudioGroup {
                    if (transactions.isEmpty()) {
                        row("暂无记录", subtitle = "充值、兑换和每次生成的扣费都会记在这里。")
                    } else {
                        transactions.forEach { tx -> item { TransactionLedgerRow(tx) } }
                    }
                }
            }
        }
    }
}

@Composable
internal fun SheetHeading(text: String) {
    StudioSectionTitle(text, Modifier.padding(start = 13.dp, end = 13.dp))
}

@Composable
internal fun SheetHint(text: String) {
    Text(
        text, modifier = Modifier.padding(start = 13.dp, end = 13.dp, top = 9.dp),
        style = MaterialTheme.typography.bodySmall, color = DreaminaTheme.colors.muted,
    )
}

@Composable
private fun FirstTrialCard(
    checkout: FirstTrialCheckout?,
    isLoading: Boolean,
    onCheckout: () -> Unit,
    onOpenCheckoutUrl: (String) -> Unit,
    onCopyPass: (String) -> Unit,
    onClearCheckout: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    StudioGroup {
        if (checkout == null) {
            row(
                "新用户首单体验", subtitle = "一次性体验积分包", badge = "首单专享",
                trailing = {
                    StudioPillButton(
                        if (isLoading) "创建中…" else "获取", onCheckout, enabled = !isLoading, height = 36.dp,
                    )
                },
            )
        } else {
            row(
                "${ProfileFormatters.formatCredits(checkout.credits)} 积分", badge = "首单专享",
                value = "¥${ProfileFormatters.formatFenToYuan(checkout.priceFen)}",
            )
            if (checkout.purchasePass.isNotBlank()) {
                row(
                    "购买凭证", subtitle = checkout.purchasePass,
                    trailing = { Icon(StudioIcons.ContentCopy, "复制凭证", Modifier.size(18.dp), tint = colors.muted) },
                    onClick = { onCopyPass(checkout.purchasePass) },
                )
            }
            item {
                Row(Modifier.padding(12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    StudioPillButton(
                        "收起", onClearCheckout, Modifier.weight(1f), height = 44.dp,
                        container = colors.surfaceSubtle, contentColor = colors.ink,
                    )
                    StudioPillButton("前往购买", { onOpenCheckoutUrl(checkout.productUrl) }, Modifier.weight(1f), height = 44.dp)
                }
            }
        }
    }
}

private fun StudioGroupScope.packageRow(
    pkg: RechargePackage,
    billing: BillingOverview?,
    serverConfig: ServerConfig,
    onOpenUrl: (String) -> Unit,
    onMissingUrl: () -> Unit,
) {
    val rawUrl = pkg.purchaseUrl?.takeIf { it.isNotBlank() }
        ?: billing?.rechargeProductUrls?.get(pkg.id)?.takeIf { it.isNotBlank() }
    val resolvedUrl = rawUrl?.let { serverConfig.resolveUrl(it) }
    val tags = listOfNotNull(pkg.badge?.takeIf { it.isNotBlank() }, "首充限定".takeIf { pkg.firstPurchaseOnly })
    row(
        title = pkg.label,
        subtitle = "${ProfileFormatters.formatCredits(pkg.credits)} 积分",
        badge = tags.joinToString(" · ").ifBlank { null },
        trailing = {
            val colors = DreaminaTheme.colors
            Column(horizontalAlignment = Alignment.End) {
                Text(
                    "¥${ProfileFormatters.formatPriceCny(pkg.priceCny)}",
                    style = MaterialTheme.typography.titleMedium.copy(fontFeatureSettings = "tnum"), color = colors.ink,
                )
                val original = pkg.originalPriceCny
                if (original != null && original > pkg.priceCny) {
                    Text(
                        "¥${ProfileFormatters.formatPriceCny(original)}",
                        style = MaterialTheme.typography.labelSmall.copy(textDecoration = TextDecoration.LineThrough),
                        color = colors.faint,
                    )
                }
            }
        },
        onClick = { if (!resolvedUrl.isNullOrBlank()) onOpenUrl(resolvedUrl) else onMissingUrl() },
    )
}

@Composable
private fun TransactionLedgerRow(tx: CreditTransaction) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth().heightIn(min = 60.6.dp).padding(start = 12.6.dp, end = 15.dp, top = 9.dp, bottom = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(1.dp)) {
            Text(ProfileFormatters.transactionTypeLabel(tx.type), style = MaterialTheme.typography.bodyLarge, color = colors.ink)
            Text(
                text = listOf(ProfileFormatters.formatShortDateTime(tx.createdAt), tx.description).filter { it.isNotBlank() }.joinToString(" · "),
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(Modifier.width(12.dp))
        Column(horizontalAlignment = Alignment.End) {
            Text(
                ProfileFormatters.formatSignedCredits(tx.amount),
                style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium, fontFeatureSettings = "tnum"),
                color = if (tx.amount > 0) colors.success else colors.ink,
            )
            Text("余额 ${ProfileFormatters.formatCredits(tx.balanceAfter)}", style = MaterialTheme.typography.labelSmall, color = colors.faint)
        }
    }
}
