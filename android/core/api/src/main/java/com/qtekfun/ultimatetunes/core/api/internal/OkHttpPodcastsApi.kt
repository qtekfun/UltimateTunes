// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.api.internal

import com.qtekfun.ultimatetunes.core.api.PodcastsApi
import com.qtekfun.ultimatetunes.core.api.TunesResult
import com.qtekfun.ultimatetunes.core.api.map
import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressBatch
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressPage
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressResult
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgressUpdate
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisode
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisodeDetail
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisodeList
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisodePage
import com.qtekfun.ultimatetunes.core.api.model.PodcastFollowRequest
import com.qtekfun.ultimatetunes.core.api.model.PodcastSearchResult
import com.qtekfun.ultimatetunes.core.api.model.PodcastShow
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowList
import java.time.Instant
import okhttp3.RequestBody.Companion.toRequestBody

private const val PODCASTS = "podcasts"
private const val SHOWS = "shows"
private const val EPISODES = "episodes"

/** [PodcastsApi] over the same transport as [OkHttpTunesApi]. */
@Suppress("TooManyFunctions") // One function per endpoint.
internal class OkHttpPodcastsApi(private val tunes: OkHttpTunesApi) : PodcastsApi {
    override suspend fun searchPodcasts(
        query: String,
        limit: Int?
    ): TunesResult<PodcastSearchResult> = tunes.ut(
        PodcastSearchResult.serializer(),
        PODCASTS,
        "search",
        query = params("q" to query, "limit" to limit)
    )

    override suspend fun followedShows(): TunesResult<List<PodcastShow>> =
        tunes.ut(PodcastShowList.serializer(), PODCASTS, SHOWS).map { it.shows }

    override suspend fun podcastShow(id: PodcastShowId): TunesResult<PodcastShow> =
        tunes.ut(PodcastShow.serializer(), PODCASTS, SHOWS, id.value)

    override suspend fun showEpisodes(
        id: PodcastShowId,
        offset: Int?,
        limit: Int?
    ): TunesResult<PodcastEpisodePage> = tunes.ut(
        PodcastEpisodePage.serializer(),
        PODCASTS,
        SHOWS,
        id.value,
        EPISODES,
        query = params("offset" to offset, "limit" to limit)
    )

    override suspend fun followShow(
        id: PodcastShowId,
        speed: Double?,
        autoDownload: Boolean?
    ): TunesResult<PodcastShow> = tunes.ut(
        PodcastShow.serializer(),
        PODCASTS,
        SHOWS,
        id.value,
        "follow",
        method = "PUT",
        body = tunes.jsonBody(
            PodcastFollowRequest.serializer(),
            PodcastFollowRequest(speed, autoDownload)
        )
    )

    override suspend fun unfollowShow(id: PodcastShowId): TunesResult<Unit> =
        tunes.utUnit(PODCASTS, SHOWS, id.value, "follow", method = "DELETE")

    override suspend fun newEpisodes(limit: Int?): TunesResult<List<PodcastEpisode>> =
        episodeList("new", limit)

    override suspend fun episodesInProgress(limit: Int?): TunesResult<List<PodcastEpisode>> =
        episodeList("continue", limit)

    private suspend fun episodeList(list: String, limit: Int?): TunesResult<List<PodcastEpisode>> =
        tunes.ut(
            PodcastEpisodeList.serializer(),
            PODCASTS,
            list,
            query = params("limit" to limit)
        ).map { it.episodes }

    override suspend fun episode(id: EpisodeId): TunesResult<PodcastEpisodeDetail> =
        tunes.ut(PodcastEpisodeDetail.serializer(), PODCASTS, EPISODES, id.value)

    override suspend fun requestEpisode(id: EpisodeId): TunesResult<PodcastEpisodeDetail> =
        tunes.ut(
            PodcastEpisodeDetail.serializer(),
            PODCASTS,
            EPISODES,
            id.value,
            "request",
            method = "POST",
            body = ByteArray(0).toRequestBody()
        )

    override suspend fun episodeProgress(
        since: Instant?,
        cursor: String?,
        limit: Int?
    ): TunesResult<EpisodeProgressPage> = tunes.ut(
        EpisodeProgressPage.serializer(),
        PODCASTS,
        "progress",
        query = params("since" to since, "cursor" to cursor, "limit" to limit)
    )

    override suspend fun putEpisodeProgress(
        updates: List<EpisodeProgressUpdate>
    ): TunesResult<EpisodeProgressResult> = tunes.ut(
        EpisodeProgressResult.serializer(),
        PODCASTS,
        "progress",
        method = "PUT",
        body = tunes.jsonBody(EpisodeProgressBatch.serializer(), EpisodeProgressBatch(updates))
    )
}
