package xyz.dreaminastudio.core.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class LocalRunCacheTest {
    @Test
    fun sameTaskIdOnTwoServersHasIndependentRows() {
        val alice = "https://one.test/api#alice"
        val bob = "https://one.test/api#bob"
        val other = "https://two.test/api#alice"
        val rows = mutableMapOf<String, String>()
        for (owner in listOf(alice, bob, other)) rows[storedRunId(owner, "same")] = owner
        assertEquals(3, rows.size)
        rows.remove(storedRunId(other, "same"))
        assertEquals(alice, rows[storedRunId(alice, "same")])
        assertEquals(bob, rows[storedRunId(bob, "same")])
        assertNotEquals(storedRunId("abc", "d:e"), storedRunId("abc:d", "e"))
        assertNotEquals(storedRunId("abc", "de"), storedRunId("abcd", "e"))
    }
}
