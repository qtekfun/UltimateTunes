// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.podcasts

import androidx.lifecycle.SavedStateHandle
import com.qtekfun.ultimatetunes.core.api.InMemoryServerConfigSource
import com.qtekfun.ultimatetunes.core.api.TunesApiFactory
import com.qtekfun.ultimatetunes.core.api.fake.FakeTunesServer
import com.qtekfun.ultimatetunes.core.api.model.EpisodeState
import com.qtekfun.ultimatetunes.ui.MainDispatcherExtension
import com.qtekfun.ultimatetunes.ui.TestCatalog
import com.qtekfun.ultimatetunes.ui.closeForTest
import com.qtekfun.ultimatetunes.ui.connectedApi
import com.qtekfun.ultimatetunes.ui.model.LoadError
import com.qtekfun.ultimatetunes.ui.model.LoadState
import com.qtekfun.ultimatetunes.ui.testClock
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.extension.ExtendWith

private const val EPISODE = "0199d6a2-4c1e-7b3a-9f10-2a6c8e016001"

@ExtendWith(MainDispatcherExtension::class)
class EpisodeViewModelTest {
    private lateinit var server: FakeTunesServer
    private val catalog = TestCatalog()
    private val created = mutableListOf<androidx.lifecycle.ViewModel>()

    @BeforeEach
    fun setUp() {
        server = FakeTunesServer().start()
    }

    @AfterEach
    fun tearDown() {
        created.forEach { it.closeForTest() }
        server.close()
        catalog.close()
    }

    private fun page(): EpisodeViewModel {
        val source = InMemoryServerConfigSource(server.serverConfig())
        val api = TunesApiFactory.createPodcasts(
            TunesApiFactory.httpClient(source),
            source,
            testClock
        )
        return EpisodeViewModel(
            SavedStateHandle(mapOf(EpisodeViewModel.ARG_ID to EPISODE)),
            api,
            connectedApi(server),
            catalog.podcasts
        ).also { created += it }
    }

    private suspend fun EpisodeViewModel.content(
        matching: (EpisodeContent) -> Boolean = { true }
    ): EpisodeContent = state
        .first { s -> (s.content as? LoadState.Ready)?.value?.let(matching) == true }
        .let { (it.content as LoadState.Ready).value }

    @Test
    fun `shows the notes and chapters`() = runBlocking {
        val content = page().content()

        assertEquals("Slack water", content.row.title)
        assertEquals(3, content.chapters.size)
        assertEquals(EpisodeState.READY, content.onServer)
    }

    @Test
    fun `with no answer it says why`() = runBlocking {
        server.dispatcher.override("ut/v1/podcasts/episodes/$EPISODE") { MockResponse(code = 500) }

        val state = page().state.first { it.content is LoadState.Failed }

        assertEquals(LoadState.Failed(LoadError.SERVER), state.content)
    }

    @Test
    fun `played and keep show at once`() = runBlocking {
        val model = page()
        model.content()

        model.setPlayed(true)
        model.content { it.row.played }
        model.setKept(true)
        model.content { it.kept && it.row.played }
        model.setPlayed(false)

        val content = model.content { !it.row.played }
        assertNull(content.row.heard)
        assertTrue(content.kept)
    }

    @Test
    fun `asking for the download shows what the server says, or why not`() = runBlocking {
        val model = page()
        model.content()

        model.request()
        model.state.first { !it.busy }
        assertNull(model.state.value.message)

        server.dispatcher.override("ut/v1/podcasts/episodes/$EPISODE/request") {
            MockResponse(code = 500)
        }
        model.request()
        assertEquals(LoadError.SERVER, model.state.first { it.message != null }.message)
        model.messageShown()
        assertNull(model.state.first { it.message == null }.message)
    }

    @Test
    fun `chapter times`() {
        assertEquals("4:30", chapterTime(270_000))
        assertEquals("1:02:03", chapterTime(3_723_000))
    }
}
