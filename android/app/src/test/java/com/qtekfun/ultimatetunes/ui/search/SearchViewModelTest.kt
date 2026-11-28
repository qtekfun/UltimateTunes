// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.search

import com.qtekfun.ultimatetunes.availability.Availability
import com.qtekfun.ultimatetunes.core.api.InMemoryServerConfigSource
import com.qtekfun.ultimatetunes.core.api.TunesApiFactory
import com.qtekfun.ultimatetunes.core.api.fake.FakeTunesServer
import com.qtekfun.ultimatetunes.core.api.model.AlbumId
import com.qtekfun.ultimatetunes.core.api.model.ArtistId
import com.qtekfun.ultimatetunes.core.api.model.SongId
import com.qtekfun.ultimatetunes.ui.FakePhoneAvailability
import com.qtekfun.ultimatetunes.ui.MainDispatcherExtension
import com.qtekfun.ultimatetunes.ui.TestCatalog
import com.qtekfun.ultimatetunes.ui.awaitFirst
import com.qtekfun.ultimatetunes.ui.closeForTest
import com.qtekfun.ultimatetunes.ui.connectedApi
import com.qtekfun.ultimatetunes.ui.dropConnection
import com.qtekfun.ultimatetunes.ui.fakeRecentSearches
import com.qtekfun.ultimatetunes.ui.jsonResponse
import com.qtekfun.ultimatetunes.ui.model.LoadState
import com.qtekfun.ultimatetunes.ui.testClock
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.extension.ExtendWith

@OptIn(ExperimentalCoroutinesApi::class)
@ExtendWith(MainDispatcherExtension::class)
class SearchViewModelTest {
    private lateinit var server: FakeTunesServer
    private lateinit var viewModel: SearchViewModel
    private val catalog = TestCatalog()
    private val phone = FakePhoneAvailability()
    private val recents = fakeRecentSearches()

    @BeforeEach
    fun setUp() {
        server = FakeTunesServer().start()
        val source = InMemoryServerConfigSource(server.serverConfig())
        val podcasts = TunesApiFactory.createPodcasts(
            TunesApiFactory.httpClient(source),
            source,
            testClock
        )
        viewModel =
            SearchViewModel(connectedApi(server), catalog.repository, phone, recents, podcasts)
    }

    @AfterEach
    fun tearDown() {
        // A search still winding down must not outlive the test dispatcher.
        viewModel.closeForTest()
        server.close()
        catalog.close()
    }

    private suspend fun results(): SearchContent =
        (viewModel.state.awaitFirst { it.results is LoadState.Ready }.results as LoadState.Ready)
            .value

    @Test
    fun `podcasts search the same words and keep the choice`() = runTest {
        viewModel.onQueryChange("tide")
        viewModel.setPodcasts(true)

        val state = viewModel.state.awaitFirst { it.podcastResults is LoadState.Ready }
        val found = (state.podcastResults as LoadState.Ready).value
        assertEquals("Tide Tables", found.shows.single().title)
        assertEquals("Slack water", found.episodes.single().title)
        assertFalse(found.isEmpty)
        viewModel.onQueryChange("")
        assertTrue(viewModel.state.value.podcasts)
        viewModel.setPodcasts(false)
        assertFalse(viewModel.state.value.podcasts)
    }

    @Test
    fun `nothing is searched before typing`() {
        assertEquals(SearchUiState(), viewModel.state.value)
        viewModel.search()
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `typing searches after a pause and lists library items before external ones`() = runTest {
        viewModel.onQueryChange("  lanterns ")
        assertEquals("  lanterns ", viewModel.state.value.query)

        val content = results()

        val request = server.takeRequest()
        assertEquals("/ut/v1/search", request.url.encodedPath)
        assertEquals("lanterns", request.url.queryParameter("q"))
        assertEquals(
            listOf(
                ArtistId("0199d6a2-4c1e-7b3a-9f10-2a6c8e01a001"),
                ArtistId("ytartist:UCh5Kp2Wq7Zt3Lm9Xv1Nb4Rs")
            ),
            content.artists.map { it.id }
        )
        assertEquals(listOf(false, true), content.artists.map { it.isExternal })
        assertEquals(listOf("Harbour Lights", "Lanterns at Dusk"), content.albums.map { it.title })
        assertEquals(AlbumId("ytalbum:MPREb_k3Vd9QmT2xL"), content.albums[1].id)
        assertTrue(content.albums[1].isExternal)
        val external = content.tracks.single { it.isExternal }
        assertEquals(SongId("yt:Qx7Lm2pZ0aB"), external.id)
        assertEquals(AlbumId("ytalbum:MPREb_k3Vd9QmT2xL"), external.albumId)
        assertTrue(content.tracks.all { it.coverUrl != null })
        assertFalse(content.isEmpty)
        assertFalse(viewModel.state.value.searching)
    }

    @Test
    fun `only the last of quick keystrokes reaches the server`() = runTest {
        viewModel.onQueryChange("l")
        viewModel.onQueryChange("la")
        viewModel.onQueryChange("lan")

        results()

        assertEquals("lan", server.takeRequest().url.queryParameter("q"))
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `the search key searches at once`() = runTest {
        viewModel.onQueryChange("lanterns")
        viewModel.search()
        advanceTimeBy(1)

        results()
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `clearing the field forgets the results`() = runTest {
        viewModel.onQueryChange("lanterns")
        results()

        viewModel.onQueryChange("")

        assertNull(viewModel.state.value.results)
        assertEquals("", viewModel.state.value.query)
    }

    @Test
    fun `no results is an empty list, not an error`() = runTest {
        server.dispatcher.override("ut/v1/search") { jsonResponse("""{"query":"zzz"}""") }
        viewModel.onQueryChange("zzz")

        assertTrue(results().isEmpty)
    }

    @Test
    fun `an unreachable server is said, and the search key asks again`() = runTest {
        server.dispatcher.override("ut/v1/search") { dropConnection() }
        viewModel.onQueryChange("lanterns")

        viewModel.state.awaitFirst { it.notice == SearchNotice.SERVER_UNREACHABLE }

        server.dispatcher.clearOverrides()
        viewModel.search()

        val answered = viewModel.state.awaitFirst { it.notice == null && !it.searching }
        assertEquals(2, (answered.results as LoadState.Ready).value.albums.size)
    }

    @Test
    fun `with no connection the phone's library is searched, ignoring case and accents`() =
        runTest {
            catalog.synced()
            phone.availability.value = Availability(online = false)

            viewModel.onQueryChange("LÍGHTHOUSE keeper")

            val state = viewModel.state.awaitFirst { it.notice != null }
            val content = (state.results as LoadState.Ready).value
            assertEquals(listOf("Lighthouse Keeper"), content.tracks.map { it.title })
            assertEquals(SearchNotice.NO_CONNECTION, state.notice)
            assertEquals(0, server.requestCount)
        }

    @Test
    fun `every word has to match, past the third one too`() = runTest {
        catalog.synced()
        phone.availability.value = Availability(online = false)

        viewModel.onQueryChange("lighthouse keeper lighthouse keeper zz")

        val state = viewModel.state.awaitFirst { it.notice != null }
        assertTrue((state.results as LoadState.Ready).value.tracks.isEmpty())
    }

    @Test
    fun `offline mode searches the phone only, and says so`() = runTest {
        catalog.synced()
        phone.availability.value = Availability(offlineMode = true)

        viewModel.onQueryChange("nothing like this")

        val state = viewModel.state.awaitFirst { it.notice != null }
        assertEquals(SearchNotice.OFFLINE_MODE, state.notice)
        assertTrue((state.results as LoadState.Ready).value.isEmpty)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `typing alone remembers nothing, submitting or opening a result does`() = runTest {
        viewModel.onQueryChange("lanterns")
        results()
        assertEquals(emptyList<String>(), viewModel.recentSearches.value)

        viewModel.remember()
        assertEquals(listOf("lanterns"), viewModel.recentSearches.value)

        viewModel.onQueryChange("  harbour  ")
        viewModel.submit()
        assertEquals(listOf("harbour", "lanterns"), viewModel.recentSearches.value)
    }

    @Test
    fun `a recent search runs again and moves first`() = runTest {
        recents.add("lanterns")
        recents.add("harbour")

        viewModel.runRecent("lanterns")

        results()
        assertEquals("lanterns", viewModel.state.value.query)
        assertEquals("lanterns", server.takeRequest().url.queryParameter("q"))
        assertEquals(listOf("lanterns", "harbour"), viewModel.recentSearches.value)
    }

    @Test
    fun `recent searches are removed one by one or all at once`() = runTest {
        recents.add("lanterns")
        recents.add("harbour")

        viewModel.removeRecent("harbour")
        assertEquals(listOf("lanterns"), viewModel.recentSearches.value)

        viewModel.clearRecents()
        assertEquals(emptyList<String>(), viewModel.recentSearches.value)
    }

    @Test
    fun `a refused key is still an error`() = runTest {
        server.dispatcher.override("ut/v1/search") { jsonResponse("{}", 401) }
        viewModel.onQueryChange("lanterns")

        val failed = viewModel.state.awaitFirst { it.results is LoadState.Failed }
        assertNull(failed.notice)
    }
}
