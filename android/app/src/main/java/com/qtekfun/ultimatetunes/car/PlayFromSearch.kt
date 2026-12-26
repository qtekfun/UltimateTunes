// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import com.qtekfun.ultimatetunes.playback.PlayerController
import com.qtekfun.ultimatetunes.playback.toTile
import javax.inject.Inject
import javax.inject.Singleton
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * "Play … on this app", said to the assistant of the phone. Any app can send that request, so only
 * the user's own library answers it: it never makes the server search or download.
 */
@Singleton
class PlayFromSearch internal constructor(
    private val library: CarLibrary,
    private val player: PlayerController,
    private val scope: CoroutineScope
) {
    @Inject
    constructor(library: CarLibrary, player: PlayerController) : this(
        library,
        player,
        CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    )

    fun play(query: String) {
        scope.launch {
            val queue = if (library.connected()) library.ownQueueFor(query) else null
            queue?.let {
                player.play(it.tracks.map { song -> song.toTile() }, it.index, it.positionMs, true)
            }
        }
    }
}
