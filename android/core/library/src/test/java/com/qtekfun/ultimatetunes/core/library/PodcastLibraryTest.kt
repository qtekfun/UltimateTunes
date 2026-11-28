// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.library

import com.qtekfun.ultimatetunes.core.api.TunesApiFactory
import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import java.time.Duration
import java.util.concurrent.CopyOnWriteArrayList
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import okhttp3.Headers.Companion.headersOf
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

private const val FIRST = "0199d6a2-4c1e-7b3a-9f10-2a6c8e016001"
private const val SHOW = "0199d6a2-4c1e-7b3a-9f10-2a6c8e015001"
private const val PROGRESS = "ut/v1/podcasts/progress"

/** The podcast part of the catalog, over the contract examples. */
class PodcastLibraryTest {
    private val harness = CatalogHarness()
    private var holding = false
    private val podcasts: PodcastLibrary = DefaultPodcastLibrary(
        TunesApiFactory.createPodcasts(
            TunesApiFactory.httpClient(harness.config),
            harness.config,
            harness.clock
        ),
        harness.database,
        harness.syncer,
        harness.config,
        harness.clock
    ) { holding }

    /** Bodies of the progress sent. */
    private val sent = CopyOnWriteArrayList<String>()

    @AfterEach
    fun close() = harness.close()

    private fun answer(body: String, code: Int = 200) = MockResponse(
        code = code,
        headers = headersOf("Content-Type", "application/json"),
        body = body
    )

    /** Serves progress: nothing new to pull; [put] answers what is sent. */
    private fun progressServer(put: String = """{"items":[],"unknown":[]}""", code: Int = 200) {
        harness.server.dispatcher.override(PROGRESS) { request ->
            if (request.method == "PUT") {
                sent += request.body?.utf8().orEmpty()
                answer(put, code)
            } else {
                answer("""{"items":[],"nextCursor":null,"syncedAt":"2026-11-27T10:00:00Z"}""")
            }
        }
    }

    private suspend fun first() = podcasts.episodes(PodcastShowId(SHOW)).first()
        .first { it.id.value == FIRST }

    @Test
    fun `stores the shows, episodes and progress`() = runBlocking {
        assertTrue(podcasts.sync())

        assertEquals("Tide Tables", podcasts.followedShows().first().first().title)
        assertEquals(1_865_000L, first().progress?.positionMs)
        assertEquals(FIRST, podcasts.inProgress().first().single().id.value)
        assertTrue(podcasts.newEpisodes().first().isNotEmpty())
    }

    @Test
    fun `shows nothing to another connection and forgets on disconnect`() = runBlocking {
        podcasts.sync()
        val mine = harness.config.config.value

        harness.config.set(harness.server.serverConfig("utk_another"))
        assertTrue(podcasts.followedShows().first().isEmpty())
        harness.config.set(mine)
        assertFalse(podcasts.followedShows().first().isEmpty())

        harness.syncer.clear()
        assertTrue(podcasts.followedShows().first().isEmpty())
    }

    @Test
    fun `a failed call leaves what was stored`() = runBlocking {
        podcasts.sync()
        harness.server.dispatcher.override("ut/v1/podcasts/shows") { answer("{}", 500) }

        assertFalse(podcasts.sync())

        assertTrue(podcasts.followedShows().first().isNotEmpty())
    }

    @Test
    fun `nothing is read or recorded before the catalog has an owner`() = runBlocking {
        podcasts.saveProgress(EpisodeId(FIRST), 10, played = false)
        harness.config.set(null)

        assertFalse(podcasts.sync())
        assertFalse(podcasts.send())
    }

    @Test
    fun `progress made offline shows at once and is sent later`() = runBlocking {
        podcasts.sync()
        progressServer(code = 500)
        harness.clock.advance(Duration.ofDays(1))

        podcasts.saveProgress(EpisodeId(FIRST), 2_000_000, played = false)
        assertEquals(2_000_000L, first().progress?.positionMs)
        assertFalse(podcasts.send())

        // The server still has the older mark: the one made here stays.
        podcasts.sync()
        assertEquals(2_000_000L, first().progress?.positionMs)

        progressServer()
        sent.clear()
        assertTrue(podcasts.send())
        assertTrue("\"positionMs\":2000000" in sent.single(), sent.single())
        assertFalse("keep" in sent.single(), sent.single())
        assertTrue(podcasts.send())
        assertEquals(1, sent.size)
    }

    @Test
    fun `keep is sent only when it was changed`() = runBlocking {
        podcasts.sync()
        progressServer()

        podcasts.saveProgress(EpisodeId(FIRST), 5, played = false, keep = true)
        podcasts.saveProgress(EpisodeId(FIRST), 6, played = true)
        assertTrue(podcasts.send())

        assertTrue("\"keep\":true" in sent.single(), sent.single())
        assertTrue(podcasts.inProgress().first().isEmpty())
        assertFalse(podcasts.newEpisodes().first().any { it.id.value == FIRST })
    }

    @Test
    fun `an episode the server does not know is dropped`() = runBlocking {
        podcasts.sync()
        progressServer("""{"items":[],"unknown":["$FIRST"]}""")

        podcasts.saveProgress(EpisodeId(FIRST), 5, played = false)

        assertTrue(podcasts.send())
        assertEquals(null, first().progress)
    }

    @Test
    fun `offline mode holds the progress`() = runBlocking {
        podcasts.sync()
        progressServer()
        holding = true

        podcasts.saveProgress(EpisodeId(FIRST), 5, played = false)

        assertFalse(podcasts.send())
        assertTrue(sent.isEmpty())
    }
}
