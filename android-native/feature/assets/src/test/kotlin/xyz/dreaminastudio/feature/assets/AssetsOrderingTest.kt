package xyz.dreaminastudio.feature.assets

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory

class AssetsOrderingTest {

    private val sampleAssets = listOf(
        LibraryAsset(id = "char-1", name = "女主林夏", category = LibraryCategory.CHARACTER),
        LibraryAsset(id = "scene-1", name = "雨夜霓虹街", category = LibraryCategory.SCENE),
        LibraryAsset(id = "char-2", name = "男主陈默", category = LibraryCategory.CHARACTER),
        LibraryAsset(id = "char-3", name = "机甲守卫", category = LibraryCategory.CHARACTER),
        LibraryAsset(id = "scene-2", name = "雪山木屋", category = LibraryCategory.SCENE),
    )

    @Test
    fun filterByCategory_returnsOnlyMatchingCategoryInOriginalOrder() {
        val characters = AssetsOrdering.filterByCategory(sampleAssets, LibraryCategory.CHARACTER)
        val scenes = AssetsOrdering.filterByCategory(sampleAssets, LibraryCategory.SCENE)

        assertEquals(listOf("char-1", "char-2", "char-3"), characters.map { it.id })
        assertEquals(listOf("scene-1", "scene-2"), scenes.map { it.id })
    }

    @Test
    fun moveUpIds_swapsWithPreviousItemInSameCategory() {
        val reordered = AssetsOrdering.moveUpIds(
            assets = sampleAssets,
            category = LibraryCategory.CHARACTER,
            assetId = "char-2",
        )

        assertEquals(listOf("char-2", "char-1", "char-3"), reordered)
    }

    @Test
    fun moveDownIds_swapsWithNextItemInSameCategory() {
        val reordered = AssetsOrdering.moveDownIds(
            assets = sampleAssets,
            category = LibraryCategory.CHARACTER,
            assetId = "char-2",
        )

        assertEquals(listOf("char-1", "char-3", "char-2"), reordered)
    }

    @Test
    fun moveUpIds_atTopOfCategory_returnsNull() {
        val result = AssetsOrdering.moveUpIds(
            assets = sampleAssets,
            category = LibraryCategory.SCENE,
            assetId = "scene-1",
        )

        assertNull(result)
    }

    @Test
    fun moveDownIds_atBottomOfCategory_returnsNull() {
        val result = AssetsOrdering.moveDownIds(
            assets = sampleAssets,
            category = LibraryCategory.SCENE,
            assetId = "scene-2",
        )

        assertNull(result)
    }

    @Test
    fun computeMovedOrderIds_unknownOrWrongCategoryAsset_returnsNull() {
        assertNull(
            AssetsOrdering.moveUpIds(
                assets = sampleAssets,
                category = LibraryCategory.CHARACTER,
                assetId = "scene-1",
            ),
        )
        assertNull(
            AssetsOrdering.moveDownIds(
                assets = sampleAssets,
                category = LibraryCategory.CHARACTER,
                assetId = "missing-id",
            ),
        )
    }
}
