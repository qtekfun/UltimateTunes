// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.player.session

import com.qtekfun.ultimatetunes.core.player.PlayableTrack
import kotlinx.coroutines.flow.Flow

/**
 * The music as a car screen browses it: folders and songs, each with an id of its own. The app
 * implements it over the library on the phone; the playback session serves it ([SessionCallback]).
 */
interface MediaTree {
    /** The folders of the first level, the tabs of the car screen. */
    val tabs: List<String>

    /** Emits when what is shown may have changed: another server, or no connection any more. */
    val changes: Flow<Unit>

    /**
     * Waits until the saved server is read (a car can start the service with the app closed) and
     * tells whether there is one.
     */
    suspend fun connected(): Boolean

    /** What is in folder [parentId], null when there is no such folder. */
    suspend fun children(parentId: String): List<MediaNode>?

    /** The folder or song [id], null when unknown. */
    suspend fun node(id: String): MediaNode?

    /** What matches [query], the library first. */
    suspend fun search(query: String): List<MediaNode>

    /** What to play when song [id] is picked: its whole list, from that song on. */
    suspend fun queueOf(id: String): TreeQueue?

    /** What to play for something said aloud; an empty [query] is "play music". */
    suspend fun queueFor(query: String): TreeQueue?

    /** Where the listening was left. */
    suspend fun lastQueue(): TreeQueue?

    companion object {
        /** Every id of the tree starts with this; no song id does. */
        const val PREFIX = "ut:"
        const val ROOT = "ut:root"
    }
}

/** A folder or a song of a [MediaTree]. */
data class MediaNode(
    val id: String,
    val title: String,
    val subtitle: String? = null,
    /** The id of its cover on the server. */
    val coverId: String? = null,
    val playable: Boolean = false,
    /** The heading it is listed under. */
    val group: String? = null,
    /** True when what is inside looks better as covers than as lines. */
    val grid: Boolean = false
)

/** Songs to play, from [index] on. */
data class TreeQueue(val tracks: List<PlayableTrack>, val index: Int = 0, val positionMs: Long = 0)
