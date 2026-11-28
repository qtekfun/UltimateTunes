// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.library

import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisode
import com.qtekfun.ultimatetunes.core.api.model.PodcastShow
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import kotlinx.coroutines.flow.Flow

/**
 * The followed shows, their latest episodes and the user's progress, kept on the phone
 * (docs/podcasts.md). Everything reads with no connection; progress made then is sent later.
 * Like the rest of the catalog, it only shows to the connection that owns it.
 */
interface PodcastLibrary {
    fun followedShows(): Flow<List<PodcastShow>>

    /** The stored episodes of a show, newest first. */
    fun episodes(showId: PodcastShowId): Flow<List<PodcastEpisode>>

    /** Episodes of the followed shows not played yet, newest first. */
    fun newEpisodes(): Flow<List<PodcastEpisode>>

    /** Episodes started and not finished, the last heard first. */
    fun inProgress(): Flow<List<PodcastEpisode>>

    /** Sends what changed and reads the server again. False: not everything could be read. */
    suspend fun sync(): Boolean

    /** Sends the progress not sent yet. False: some still waits. */
    suspend fun send(): Boolean

    /** Records progress made now. [keep] null leaves "keep" as it was. */
    suspend fun saveProgress(
        episodeId: EpisodeId,
        positionMs: Long,
        played: Boolean,
        keep: Boolean? = null
    )
}
