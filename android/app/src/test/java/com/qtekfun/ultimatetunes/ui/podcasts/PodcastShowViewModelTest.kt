// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.podcasts

import androidx.lifecycle.SavedStateHandle
import com.qtekfun.ultimatetunes.core.api.InMemoryServerConfigSource
import com.qtekfun.ultimatetunes.core.api.TunesApiFactory
import com.qtekfun.ultimatetunes.core.api.fake.FakeTunesServer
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
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.extension.ExtendWith

private const val SHOW = "0199d6a2-4c1e-7b3a-9f10-2a6c8e015001"

@ExtendWith(MainDispatcherExtension::class)
class PodcastShowViewModelTest {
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

    private fun page(): PodcastShowViewModel {
        val source = InMemoryServerConfigSource(server.serverConfig())
        val api = TunesApiFactory.createPodcasts(
            TunesApiFactory.httpClient(source),
            source,
            testClock
        )
        return PodcastShowViewModel(
            SavedStateHandle(mapOf(PodcastShowViewModel.ARG_ID to SHOW)),
            api,
            connectedApi(server),
            catalog.podcasts
        ).also { created += it }
    }

    private suspend fun PodcastShowViewModel.content() =
        (state.first { it.content is LoadState.Ready }.content as LoadState.Ready).value

    @Test
    fun `shows the show and its episodes from the server`() = runBlocking {
        val content = page().content()

        assertEquals("Tide Tables", content.title)
        assertTrue(content.following)
        assertEquals("Slack water", content.episodes.first().title)
        assertEquals(73L, content.episodes.first().minutes)
        assertTrue(content.episodes.first().heard!! > 0f)
    }

    @Test
    fun `with no answer and nothing stored it says why`() = runBlocking {
        server.dispatcher.override("ut/v1/podcasts/shows/$SHOW") { MockResponse(code = 500) }

        val state = page().state.first { it.content is LoadState.Failed }

        assertEquals(LoadState.Failed(LoadError.SERVER), state.content)
    }

    @Test
    fun `a stored show reads with no connection`() = runBlocking {
        catalog.podcasts.sync()
        server.dispatcher.override("ut/v1/podcasts/shows/$SHOW") { MockResponse(code = 500) }

        val content = page().content()

        assertEquals("Tide Tables", content.title)
        assertTrue(content.episodes.isNotEmpty())
    }

    @Test
    fun `a change that fails is told once`() = runBlocking {
        val model = page()
        model.content()
        server.dispatcher.override("ut/v1/podcasts/shows/$SHOW/follow") {
            MockResponse(code = 500)
        }

        model.unfollow()
        val state = model.state.first { it.message != null }

        assertEquals(LoadError.SERVER, state.message)
        model.messageShown()
        assertEquals(null, model.state.first { it.message == null }.message)
    }

    @Test
    fun `follow and the automatic download reach the server`() = runBlocking {
        val model = page()
        model.content()

        model.setAutoDownload(true)
        model.state.first { !it.busy }
        model.follow()
        model.state.first { !it.busy }

        assertEquals(null, model.state.value.message)
    }
}
