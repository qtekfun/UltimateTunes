// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.api

import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressPage
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressResult
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressUpdate
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisode
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisodeDetail
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisodePage
import com.qtekfun.ultimatetunes.core.api.model.PodcastSearchResult
import com.qtekfun.ultimatetunes.core.api.model.PodcastShow
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import java.time.Instant

/**
 * The podcast calls of the user's server (`/ut/v1/podcasts`, docs/podcasts.md). Same rules as
 * [TunesApi]: the configured server and key, and [TunesResult] for every outcome.
 */
@Suppress("TooManyFunctions") // One function per endpoint.
interface PodcastsApi {
    /** `GET /ut/v1/podcasts/search`: shows and episodes on YouTube Music. */
    suspend fun searchPodcasts(query: String, limit: Int? = null): TunesResult<PodcastSearchResult>

    /** `GET /ut/v1/podcasts/shows`: the followed shows. */
    suspend fun followedShows(): TunesResult<List<PodcastShow>>

    suspend fun podcastShow(id: PodcastShowId): TunesResult<PodcastShow>

    /** Episodes of a show, newest first. */
    suspend fun showEpisodes(
        id: PodcastShowId,
        offset: Int? = null,
        limit: Int? = null
    ): TunesResult<PodcastEpisodePage>

    /** Follows, or changes the settings given (null keeps the value). */
    suspend fun followShow(
        id: PodcastShowId,
        speed: Double? = null,
        autoDownload: Boolean? = null
    ): TunesResult<PodcastShow>

    suspend fun unfollowShow(id: PodcastShowId): TunesResult<Unit>

    /** `GET /ut/v1/podcasts/new`: new episodes of the followed shows. */
    suspend fun newEpisodes(limit: Int? = null): TunesResult<List<PodcastEpisode>>

    /** `GET /ut/v1/podcasts/continue`: episodes started and not finished. */
    suspend fun episodesInProgress(limit: Int? = null): TunesResult<List<PodcastEpisode>>

    suspend fun episode(id: EpisodeId): TunesResult<PodcastEpisodeDetail>

    /** Asks the server to download an episode. */
    suspend fun requestEpisode(id: EpisodeId): TunesResult<PodcastEpisodeDetail>

    /** The caller's progress changed [since] a previous sync, paged by [cursor]. */
    suspend fun episodeProgress(
        since: Instant? = null,
        cursor: String? = null,
        limit: Int? = null
    ): TunesResult<EpisodeProgressPage>

    /** Sends at most 200 changes; the newest `changedAt` wins on the server. */
    suspend fun putEpisodeProgress(
        updates: List<EpisodeProgressUpdate>
    ): TunesResult<EpisodeProgressResult>
}
