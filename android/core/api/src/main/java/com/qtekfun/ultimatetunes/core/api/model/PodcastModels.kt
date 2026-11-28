// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.api.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/* Podcast models of `/ut/v1/podcasts` (contracts/openapi/ut-v1.yaml, docs/podcasts.md). */

/** A show: a UUID, or `ytpodcast:<playlistId>` while the server has no row for it. */
@Serializable
@JvmInline
value class PodcastShowId(val value: String) {
    override fun toString(): String = value
}

/** An episode: a UUID, or `ytepisode:<videoId>` while the server has no row for it. */
@Serializable
@JvmInline
value class EpisodeId(val value: String) {
    override fun toString(): String = value
}

/** The caller's follow of a show. */
@Serializable
data class PodcastFollow(val speed: Double, val autoDownload: Boolean, val followedAt: Timestamp)

/** `follow` is null when the caller does not follow the show. */
@Serializable
data class PodcastShow(
    val id: PodcastShowId,
    val source: String,
    val title: String,
    val author: String? = null,
    val description: String? = null,
    val coverArt: CoverArtId,
    val follow: PodcastFollow? = null,
    val refreshedAt: Timestamp? = null
)

@Serializable
data class PodcastShowList(val shows: List<PodcastShow>)

/** The episode's file on the server. `DOWNLOADING` includes queued. */
@Serializable
enum class EpisodeState {
    @SerialName("remote")
    REMOTE,

    @SerialName("downloading")
    DOWNLOADING,

    @SerialName("ready")
    READY,

    @SerialName("failed")
    FAILED
}

/** Where the caller is in an episode; [changedAt] is when it happened on the device. */
@Serializable
data class EpisodeProgress(
    val episodeId: EpisodeId,
    val positionMs: Long,
    val played: Boolean,
    val keep: Boolean,
    val changedAt: Timestamp
)

@Serializable
data class PodcastEpisode(
    val id: EpisodeId,
    val showId: PodcastShowId,
    val showTitle: String,
    val title: String,
    val coverArt: CoverArtId,
    val publishedAt: Timestamp? = null,
    val durationMs: Long? = null,
    val addedAt: Timestamp,
    val state: EpisodeState,
    val sizeBytes: Long? = null,
    val progress: EpisodeProgress? = null
)

@Serializable
data class PodcastEpisodeList(val episodes: List<PodcastEpisode>)

/** A page of a show's episodes, newest first; [nextOffset] is null on the last one. */
@Serializable
data class PodcastEpisodePage(val episodes: List<PodcastEpisode>, val nextOffset: Int? = null)

@Serializable
data class PodcastChapter(val startMs: Long, val title: String)

/** [code] is a worker error code (contracts/errors.md), e.g. `episode_over_limit`. */
@Serializable
data class EpisodeDownloadError(val code: String, val message: String)

/** [streamable]: playing would start now. */
@Serializable
data class EpisodeDownload(
    val progress: Double,
    val bytesDownloaded: Long? = null,
    val sizeBytes: Long? = null,
    val streamable: Boolean,
    val error: EpisodeDownloadError? = null
)

/** An episode with its notes and chapters; [download] is set while downloading or failed. */
@Serializable
data class PodcastEpisodeDetail(
    val id: EpisodeId,
    val showId: PodcastShowId,
    val showTitle: String,
    val title: String,
    val coverArt: CoverArtId,
    val publishedAt: Timestamp? = null,
    val durationMs: Long? = null,
    val addedAt: Timestamp,
    val state: EpisodeState,
    val sizeBytes: Long? = null,
    val progress: EpisodeProgress? = null,
    val description: String? = null,
    val chapters: List<PodcastChapter> = emptyList(),
    val download: EpisodeDownload? = null
)

@Serializable
data class PodcastShowHit(
    val id: PodcastShowId,
    val title: String,
    val author: String? = null,
    val coverArt: CoverArtId,
    val following: Boolean
)

/** [publishedDate] is a day (`YYYY-MM-DD`), when the search gives one. */
@Serializable
data class PodcastEpisodeHit(
    val id: EpisodeId,
    val showId: PodcastShowId,
    val showTitle: String,
    val title: String,
    val coverArt: CoverArtId,
    val publishedDate: String? = null
)

@Serializable
data class PodcastSearchResult(
    val query: String,
    val shows: List<PodcastShowHit>,
    val episodes: List<PodcastEpisodeHit>
)

/** Body of `PUT …/follow`: an omitted field keeps its value. */
@Serializable
data class PodcastFollowRequest(val speed: Double? = null, val autoDownload: Boolean? = null)

/** One progress change to send; [keep] omitted means unchanged. */
@Serializable
data class EpisodeProgressUpdate(
    val episodeId: EpisodeId,
    val positionMs: Long,
    val played: Boolean,
    val keep: Boolean? = null,
    val changedAt: Timestamp
)

@Serializable
data class EpisodeProgressBatch(val items: List<EpisodeProgressUpdate>)

/** What the server holds now; the client drops the updates of the [unknown] episodes. */
@Serializable
data class EpisodeProgressResult(
    val items: List<EpisodeProgress>,
    val unknown: List<EpisodeId> = emptyList()
)

/** Send [syncedAt] of the first page as `since` on the next sync. */
@Serializable
data class EpisodeProgressPage(
    val items: List<EpisodeProgress>,
    val nextCursor: String? = null,
    val syncedAt: Timestamp
)
