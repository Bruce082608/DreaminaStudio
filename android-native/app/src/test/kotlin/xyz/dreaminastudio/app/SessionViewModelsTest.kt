package xyz.dreaminastudio.app

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class SessionViewModelsTest {
    class Draft : ViewModel() {
        var cleared = false
        override fun onCleared() { cleared = true }
    }

    @Test
    fun draftsSurviveRotationButNotAnotherSessionWithTheSameUserId() {
        val workspace = SessionViewModels()
        val provider = ViewModelProvider(workspace, ViewModelProvider.NewInstanceFactory())
        val firstLogin = Any()
        workspace.select(firstLogin)
        val draft = provider["create_same", Draft::class.java]
        workspace.select(firstLogin)
        assertSame(draft, provider["create_same", Draft::class.java])
        workspace.select(null)
        assertTrue(draft.cleared)
        workspace.select(Any())
        val second = provider["create_same", Draft::class.java]
        assertNotSame(draft, second)
        workspace.select(Any())
        assertTrue(second.cleared)
    }
}
