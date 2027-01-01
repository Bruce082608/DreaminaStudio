package xyz.dreaminastudio.core.designsystem

import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val WordmarkFont = FontFamily(Font(R.font.studio_wordmark, FontWeight.Black))

/** The 梦之镜 picture mark. */
@Composable
fun StudioLogo(modifier: Modifier = Modifier, size: Dp = 44.dp) {
    Image(
        painter = painterResource(R.drawable.studio_logo),
        contentDescription = "梦之镜",
        modifier = modifier.size(size).clip(RoundedCornerShape(size * 0.28f)).studioOutline(DreaminaTheme.colors.line, size * 0.28f),
    )
}

/** The 梦之镜 name, set in a three-glyph subset of Noto Serif SC (see licenses/). */
@Composable
fun StudioWordmark(modifier: Modifier = Modifier) {
    Text(
        text = "梦之镜",
        modifier = modifier,
        style = TextStyle(fontFamily = WordmarkFont, fontWeight = FontWeight.Black, fontSize = 23.sp, lineHeight = 28.sp),
        color = DreaminaTheme.colors.ink,
        maxLines = 1,
    )
}
