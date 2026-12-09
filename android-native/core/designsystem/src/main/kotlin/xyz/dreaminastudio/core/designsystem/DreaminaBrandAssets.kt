package xyz.dreaminastudio.core.designsystem

import androidx.annotation.DrawableRes
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import java.util.Locale

@Composable
fun DreaminaProviderIcon(
    provider: String,
    modifier: Modifier = Modifier,
    size: Dp = 18.dp,
) {
    val normalized = provider.trim().lowercase(Locale.ROOT)
    val resId = when {
        normalized.contains("jimeng") || normalized.contains("seedance") -> R.drawable.ic_provider_jimeng
        normalized.contains("minimax") || normalized.contains("hailuo") -> R.drawable.ic_provider_minimax
        normalized.contains("volc") || normalized.contains("ark") -> R.drawable.ic_provider_volcengine
        normalized.contains("comfy") -> R.drawable.ic_provider_comfyui
        else -> null
    }

    if (resId != null) {
        Image(
            painter = painterResource(id = resId),
            contentDescription = provider,
            modifier = modifier.size(size),
        )
    } else {
        Icon(
            imageVector = Icons.Rounded.AutoAwesome,
            contentDescription = provider,
            tint = DreaminaTheme.colors.brand,
            modifier = modifier.size(size),
        )
    }
}

data class ShotTemplateItem(
    val id: String,
    val title: String,
    val subtitle: String,
    val prompt: String,
    @param:DrawableRes val imageRes: Int,
)

val DreaminaShotTemplates: List<ShotTemplateItem> = listOf(
    ShotTemplateItem(
        id = "atmosphere",
        title = "氛围大片",
        subtitle = "电影光影 · 情绪叙事",
        prompt = "电影感逆光氛围，柔和体积光穿透薄雾，细腻胶片颗粒，浅景深构图，高级静谧色调",
        imageRes = R.drawable.tpl_atmosphere,
    ),
    ShotTemplateItem(
        id = "portrait",
        title = "质感人像",
        subtitle = "胶片肌理 · 浅景深",
        prompt = "85mm 电影定焦人像，自然窗口侧光勾勒轮廓，真实皮肤纹理与眼神光，柔和虚化背景",
        imageRes = R.drawable.tpl_portrait,
    ),
    ShotTemplateItem(
        id = "product",
        title = "商业产品",
        subtitle = "棚拍高光 · 静物质感",
        prompt = "极简高端商业棚拍，精准高光过渡与材质反射，干净纯色台面投影，微距细节清晰锐利",
        imageRes = R.drawable.tpl_product,
    ),
    ShotTemplateItem(
        id = "turntable",
        title = "环绕展示",
        subtitle = "360° 运镜 · 空间纵深",
        prompt = "稳定流畅的 360 度环绕推进镜头，主体居中保持稳定，环境光影随视角自然流转",
        imageRes = R.drawable.tpl_turntable,
    ),
)

@DrawableRes
val DreaminaAuthWallpaperRes: Int = R.drawable.bg_auth_wallpaper

@DrawableRes
val DreaminaHomeHeroRes: Int = R.drawable.bg_home_hero
