// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.api

import com.qtekfun.ultimatetunes.core.api.fake.FakeTunesServer
import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressUpdate
import com.qtekfun.ultimatetunes.core.api.model.EpisodeState
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

/** Every [PodcastsApi] call against the contract-backed fake server. */
class PodcastsApiFakeServerTest {
    private val clock = Clock.fixed(Instant.parse("2026-11-28T08:00:00Z"), ZoneOffset.UTC)
    private val show = PodcastShowId("0199d6a2-4c1e-7b3a-9f10-2a6c8e015001")
    private val episode = EpisodeId("0199d6a2-4c1e-7b3a-9f10-2a6c8e016001")
    private lateinit var server: FakeTunesServer
    private lateinit var api: PodcastsApi

    @BeforeEach
    fun setUp() {
        server = FakeTunesServer().start()
        val source = InMemoryServerConfigSource(server.serverConfig())
        api = TunesApiFactory.createPodcasts(TunesApiFactory.httpClient(source), source, clock)
    }

    @AfterEach
    fun tearDown() {
        server.close()
    }

    private fun <T> TunesResult<T>.value(): T {
        assertTrue(this is TunesResult.Success, "Expected success, got $this")
        return (this as TunesResult.Success).value
    }

    private fun sent(): String {
        val request = server.takeRequest()
        return "${request.method} ${request.url.encodedPath}" +
            request.url.encodedQuery?.let { "?$it" }.orEmpty()
    }

    @Test
    fun `search and follows`() = runTest {
        assertEquals("tide", api.searchPodcasts("tide", limit = 5).value().query)
        assertEquals("GET /ut/v1/podcasts/search?q=tide&limit=5", sent())
        assertTrue(api.followedShows().value().isNotEmpty())
        assertEquals("GET /ut/v1/podcasts/shows", sent())
        assertEquals("Tide Tables", api.podcastShow(show).value().title)
        assertEquals("GET /ut/v1/podcasts/shows/${show.value}", sent())
        api.followShow(show, speed = 1.5).value()
        assertEquals("PUT /ut/v1/podcasts/shows/${show.value}/follow", sent())
        api.unfollowShow(show).value()
        assertEquals("DELETE /ut/v1/podcasts/shows/${show.value}/follow", sent())
    }

    @Test
    fun `episode lists and details`() = runTest {
        val page = api.showEpisodes(show, offset = 0, limit = 30).value()
        assertEquals(null, page.nextOffset)
        assertEquals(EpisodeState.READY, page.episodes.first().state)
        assertEquals("GET /ut/v1/podcasts/shows/${show.value}/episodes?offset=0&limit=30", sent())
        assertTrue(api.newEpisodes().value().isNotEmpty())
        assertEquals("GET /ut/v1/podcasts/new", sent())
        assertTrue(api.episodesInProgress(limit = 3).value().isNotEmpty())
        assertEquals("GET /ut/v1/podcasts/continue?limit=3", sent())
        assertEquals(3, api.episode(episode).value().chapters.size)
        assertEquals("GET /ut/v1/podcasts/episodes/${episode.value}", sent())
        api.requestEpisode(episode).value()
        assertEquals("POST /ut/v1/podcasts/episodes/${episode.value}/request", sent())
    }

    @Test
    fun `progress both ways`() = runTest {
        val since = Instant.parse("2026-11-27T08:00:00Z")
        val page = api.episodeProgress(since = since).value()
        assertEquals(1_865_000L, page.items.single().positionMs)
        assertEquals("GET /ut/v1/podcasts/progress?since=2026-11-27T08%3A00%3A00Z", sent())
        val update = EpisodeProgressUpdate(episode, 10, played = false, changedAt = since)
        assertTrue(api.putEpisodeProgress(listOf(update)).value().unknown.isEmpty())
        val request = server.takeRequest()
        assertEquals("PUT", request.method)
        val body = request.body?.utf8().orEmpty()
        assertTrue("\"changedAt\":\"2026-11-27T08:00:00Z\"" in body, body)
        assertTrue("keep" !in body, body)
    }

    @Test
    fun `without a server nothing is sent`() = runTest {
        val source = InMemoryServerConfigSource()
        val none = TunesApiFactory.createPodcasts(TunesApiFactory.httpClient(source), source, clock)
        assertEquals(TunesResult.NotConfigured, none.followedShows())
        assertEquals(TunesResult.NotConfigured, none.unfollowShow(show))
    }
}
