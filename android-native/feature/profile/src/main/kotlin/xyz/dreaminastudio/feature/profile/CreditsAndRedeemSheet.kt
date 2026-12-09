package xyz.dreaminastudio.feature.profile

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.automirrored.outlined.ReceiptLong
import androidx.compose.material.icons.outlined.AccountBalanceWallet
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ConfirmationNumber
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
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
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaCard
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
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

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "积分与兑换",
        subtitle = "充值套餐、输入兑换码或查看每笔积分消耗与到账记录",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 560.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Balance Hero Card
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = colors.goldSoft,
                border = BorderStroke(1.dp, colors.warmLine),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(42.dp)
                                .background(colors.surface, CircleShape),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.AccountBalanceWallet,
                                contentDescription = null,
                                tint = colors.goldWarm,
                            )
                        }
                        Column {
                            Text(
                                text = "当前可用积分",
                                style = MaterialTheme.typography.labelMedium,
                                color = colors.warmInk,
                            )
                            Text(
                                text = ProfileFormatters.formatCredits(balance),
                                style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.Bold),
                                color = colors.ink,
                            )
                        }
                    }

                    IconButton(
                        onClick = onRefresh,
                        enabled = !uiState.isRefreshing,
                    ) {
                        if (uiState.isRefreshing) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(18.dp),
                                strokeWidth = 2.dp,
                                color = colors.warmInk,
                            )
                        } else {
                            Icon(
                                imageVector = Icons.Outlined.Refresh,
                                contentDescription = "刷新积分明细",
                                tint = colors.warmInk,
                            )
                        }
                    }
                }
            }

            // Inline feedback banner inside sheet
            SheetInlineFeedback(
                bannerMessage = uiState.bannerMessage,
                errorMessage = localError ?: uiState.errorMessage,
            )

            // First-trial checkout card
            if (billing?.firstTrialCheckoutAvailable == true) {
                FirstTrialCard(
                    checkout = checkout,
                    isLoading = uiState.isCheckingOutTrial,
                    onCheckout = onCheckoutFirstTrial,
                    onOpenCheckoutUrl = { url ->
                        val resolved = uiState.serverConfig.resolveUrl(url)
                        openExternalUrl(context, resolved)
                    },
                    onCopyPass = { pass ->
                        if (copyToClipboard(context, "Purchase Pass", pass)) {
                            onShowMessage("已复制首单口令：$pass")
                        }
                    },
                    onClearCheckout = onClearFirstTrialCheckout,
                )
            }

            // Code redemption section
            DreaminaCard(
                modifier = Modifier.fillMaxWidth(),
                containerColor = colors.surface,
                borderColor = colors.line,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.ConfirmationNumber,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                        tint = colors.brandInk,
                    )
                    Text(
                        text = "兑换码充值",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                }
                Spacer(modifier = Modifier.height(10.dp))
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
                    keyboardActions = KeyboardActions(
                        onDone = {
                            val normalized = ProfileFormatters.normalizeRedeemCode(redeemInput)
                            if (!ProfileFormatters.isValidRedeemCode(normalized)) {
                                localError = "请输入有效的兑换码（例如 DS-XXXX-XXXX）"
                            } else {
                                redeemInput = normalized
                                onRedeemCode(normalized)
                            }
                        },
                    ),
                )
                Spacer(modifier = Modifier.height(10.dp))
                DreaminaPrimaryButton(
                    text = if (uiState.isRedeeming) "兑换中…" else "立即兑换",
                    onClick = {
                        val normalized = ProfileFormatters.normalizeRedeemCode(redeemInput)
                        if (!ProfileFormatters.isValidRedeemCode(normalized)) {
                            localError = "请输入有效的兑换码（例如 DS-XXXX-XXXX）"
                        } else {
                            redeemInput = normalized
                            onRedeemCode(normalized)
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                    loading = uiState.isRedeeming,
                    enabled = !uiState.isRedeeming,
                )
                if (billing != null && !billing.redeemRechargeEnabled) {
                    Spacer(modifier = Modifier.height(6.dp))
                    Text(
                        text = "提示：若服务端未开放自助兑换码，请联系管理员充值",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.faint,
                    )
                }
            }

            // Recharge Packages
            val enabledPackages = billing?.packages.orEmpty().filter { it.enabled }
            if (enabledPackages.isNotEmpty()) {
                Text(
                    text = "积分充值套餐",
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    enabledPackages.forEach { pkg ->
                        RechargePackageCard(
                            pkg = pkg,
                            billing = billing,
                            serverConfig = uiState.serverConfig,
                            onOpenUrl = { url ->
                                val ok = openExternalUrl(context, url)
                                if (!ok) {
                                    onShowMessage("无法打开购买链接")
                                }
                            },
                            onMissingUrl = {
                                onShowMessage("该套餐暂未配置线上支付链接，可使用兑换码充值")
                            },
                        )
                    }
                }
            }

            // Transaction Ledger
            Text(
                text = "积分明细",
                style = MaterialTheme.typography.titleSmall,
                color = colors.ink,
            )

            val transactions = billing?.transactions.orEmpty()
            if (transactions.isEmpty()) {
                DreaminaCard(
                    modifier = Modifier.fillMaxWidth(),
                    containerColor = colors.surfaceSubtle,
                    borderColor = colors.lineSoft,
                ) {
                    DreaminaEmptyState(
                        icon = {
                            Icon(
                                imageVector = Icons.AutoMirrored.Outlined.ReceiptLong,
                                contentDescription = null,
                                modifier = Modifier.size(24.dp),
                            )
                        },
                        title = "暂无积分流水",
                        subtitle = "充值到账、兑换码或视频/图片生成扣费都会在此记录",
                    )
                }
            } else {
                DreaminaCard(
                    modifier = Modifier.fillMaxWidth(),
                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp),
                ) {
                    transactions.forEachIndexed { index, tx ->
                        TransactionLedgerRow(tx = tx)
                        if (index < transactions.lastIndex) {
                            HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                        }
                    }
                }
            }
        }
    }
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
    DreaminaCard(
        modifier = Modifier.fillMaxWidth(),
        containerColor = colors.brandSoft,
        borderColor = colors.brandLine,
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.weight(1f),
            ) {
                Icon(
                    imageVector = Icons.Outlined.AutoAwesome,
                    contentDescription = null,
                    tint = colors.brandInk,
                )
                Column {
                    Text(
                        text = "新用户首单体验特惠",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.brandInk,
                    )
                    Text(
                        text = "一次性体验积分包，支持直达安全收银台",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
            }
            DreaminaStatusBadge(text = "首单专享", tone = BadgeTone.Warm)
        }

        Spacer(modifier = Modifier.height(10.dp))

        if (checkout == null) {
            DreaminaPrimaryButton(
                text = if (isLoading) "正在创建订单…" else "获取首单体验通道",
                onClick = onCheckout,
                modifier = Modifier.fillMaxWidth(),
                loading = isLoading,
                enabled = !isLoading,
            )
        } else {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = colors.surface,
                border = BorderStroke(1.dp, colors.brandLine),
            ) {
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = "${ProfileFormatters.formatCredits(checkout.credits)} 积分",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                        )
                        Text(
                            text = "¥${ProfileFormatters.formatFenToYuan(checkout.priceFen)}",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.brandInk,
                        )
                    }
                    if (checkout.purchasePass.isNotBlank()) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "购买凭证：${checkout.purchasePass}",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                                modifier = Modifier.weight(1f),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            DreaminaSecondaryButton(
                                text = "复制凭证",
                                onClick = { onCopyPass(checkout.purchasePass) },
                                leadingIcon = {
                                    Icon(
                                        imageVector = Icons.Outlined.ContentCopy,
                                        contentDescription = null,
                                        modifier = Modifier.size(14.dp),
                                    )
                                },
                            )
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        DreaminaPrimaryButton(
                            text = "前往购买",
                            onClick = { onOpenCheckoutUrl(checkout.productUrl) },
                            modifier = Modifier.weight(1f),
                        )
                        DreaminaSecondaryButton(
                            text = "收起",
                            onClick = onClearCheckout,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun RechargePackageCard(
    pkg: RechargePackage,
    billing: BillingOverview?,
    serverConfig: ServerConfig,
    onOpenUrl: (String) -> Unit,
    onMissingUrl: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val rawUrl = pkg.purchaseUrl?.takeIf { it.isNotBlank() }
        ?: billing?.rechargeProductUrls?.get(pkg.id)?.takeIf { it.isNotBlank() }
    val resolvedUrl = rawUrl?.let { serverConfig.resolveUrl(it) }

    Surface(
        onClick = {
            if (!resolvedUrl.isNullOrBlank()) {
                onOpenUrl(resolvedUrl)
            } else {
                onMissingUrl()
            }
        },
        modifier = Modifier
            .fillMaxWidth()
            .tactilePress(),
        shape = RoundedCornerShape(14.dp),
        color = colors.surface,
        border = BorderStroke(1.dp, if (!pkg.badge.isNullOrBlank()) colors.brandLine else colors.line),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = pkg.label,
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    if (!pkg.badge.isNullOrBlank()) {
                        DreaminaStatusBadge(text = pkg.badge!!, tone = BadgeTone.Warm)
                    }
                    if (pkg.firstPurchaseOnly) {
                        DreaminaStatusBadge(text = "首充限定", tone = BadgeTone.Brand)
                    }
                }
                Text(
                    text = "${ProfileFormatters.formatCredits(pkg.credits)} 创作积分",
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        text = "¥${ProfileFormatters.formatPriceCny(pkg.priceCny)}",
                        style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                        color = colors.brandInk,
                    )
                    val orig = pkg.originalPriceCny
                    if (orig != null && orig > pkg.priceCny) {
                        Text(
                            text = "¥${ProfileFormatters.formatPriceCny(orig)}",
                            style = MaterialTheme.typography.labelSmall.copy(
                                textDecoration = TextDecoration.LineThrough,
                            ),
                            color = colors.faint,
                        )
                    }
                }
                if (!resolvedUrl.isNullOrBlank()) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Outlined.OpenInNew,
                        contentDescription = null,
                        modifier = Modifier.size(16.dp),
                        tint = colors.muted,
                    )
                }
            }
        }
    }
}

@Composable
private fun TransactionLedgerRow(tx: CreditTransaction) {
    val colors = DreaminaTheme.colors
    val isPositive = tx.amount > 0
    val isNegative = tx.amount < 0
    val amountColor = when {
        isPositive -> colors.success
        isNegative -> colors.dangerInk
        else -> colors.muted
    }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 10.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    text = ProfileFormatters.transactionTypeLabel(tx.type),
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.ink,
                )
                Text(
                    text = ProfileFormatters.formatShortDateTime(tx.createdAt),
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.faint,
                )
            }
            if (tx.description.isNotBlank()) {
                Text(
                    text = tx.description,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        Spacer(modifier = Modifier.width(12.dp))

        Column(horizontalAlignment = Alignment.End) {
            Text(
                text = ProfileFormatters.formatSignedCredits(tx.amount),
                style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold),
                color = amountColor,
            )
            Text(
                text = "余额 ${ProfileFormatters.formatCredits(tx.balanceAfter)}",
                style = MaterialTheme.typography.labelSmall,
                color = colors.faint,
            )
        }
    }
}

@Composable
internal fun SheetInlineFeedback(
    bannerMessage: String?,
    errorMessage: String?,
) {
    val colors = DreaminaTheme.colors
    if (!errorMessage.isNullOrBlank()) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(10.dp),
            color = colors.dangerSoft,
            border = BorderStroke(1.dp, colors.dangerLine),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.ErrorOutline,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                    tint = colors.dangerInk,
                )
                Text(
                    text = errorMessage,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.dangerInk,
                )
            }
        }
    } else if (!bannerMessage.isNullOrBlank()) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(10.dp),
            color = colors.successSoft,
            border = BorderStroke(1.dp, colors.successLine),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.CheckCircle,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                    tint = colors.success,
                )
                Text(
                    text = bannerMessage,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.success,
                )
            }
        }
    }
}
