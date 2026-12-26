// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

@file:OptIn(UnstableApi::class)

package com.qtekfun.ultimatetunes.core.player.session

import android.content.Context
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.LibraryResult
import androidx.media3.session.MediaLibraryService.LibraryParams
import androidx.media3.session.MediaLibraryService.MediaLibrarySession
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSession.ConnectionResult
import androidx.media3.session.MediaSession.ControllerInfo
import androidx.media3.session.MediaSession.MediaItemsWithStartPosition
import androidx.media3.session.SessionError
import com.google.common.collect.ImmutableList
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import com.google.common.util.concurrent.SettableFuture
import com.qtekfun.ultimatetunes.core.api.TunesApi
import com.qtekfun.ultimatetunes.core.player.R
import com.qtekfun.ultimatetunes.core.player.media.MediaItems
import com.qtekfun.ultimatetunes.core.player.media.TreeItems
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/**
 * Answers the controllers of the playback session.
 *
 * Only the app itself, the Android Auto app ([ControllerPolicy]) and controllers Media3 marks as
 * trusted may read the library and change the queue; any other app gets Media3's restricted
 * command set without the queue commands and without the library, so it can neither make the server
 * download anything nor see what is in it. "Trusted" means the system (notification, Bluetooth,
 * headsets), apps holding MEDIA_CONTENT_CONTROL **and enabled notification-listener apps**: the
 * user granted those access to every notification, so they also count as trusted here.
 */
@Suppress("TooManyFunctions") // One function per request of a controller.
class SessionCallback(
    private val context: Context,
    private val policy: ControllerPolicy,
    private val tree: MediaTree,
    private val api: TunesApi,
    private val scope: CoroutineScope
) : MediaLibrarySession.Callback {
    override fun onConnect(session: MediaSession, controller: ControllerInfo): ConnectionResult {
        val allowed = controller.isTrusted ||
            policy.isApp(controller.packageName, controller.uid) ||
            policy.isCar(controller.packageName, controller.uid)
        val result = ConnectionResult.AcceptedResultBuilder(session, controller)
        if (allowed) {
            result.setAvailablePlayerCommands(ConnectionResult.DEFAULT_PLAYER_COMMANDS)
                .setAvailableSessionCommands(
                    ConnectionResult.DEFAULT_SESSION_AND_LIBRARY_COMMANDS
                )
        } else {
            result.setAvailablePlayerCommands(
                ConnectionResult.DEFAULT_UNTRUSTED_PLAYER_COMMANDS.buildUpon()
                    .removeAll(Player.COMMAND_SET_MEDIA_ITEM, Player.COMMAND_CHANGE_MEDIA_ITEMS)
                    .build()
            ).setAvailableSessionCommands(ConnectionResult.DEFAULT_SESSION_COMMANDS)
        }
        return result.build()
    }

    /** Resolves the stream URL of every item a controller adds (see [MediaItems.resolve]). */
    override fun onAddMediaItems(
        mediaSession: MediaSession,
        controller: ControllerInfo,
        mediaItems: List<MediaItem>
    ): ListenableFuture<List<MediaItem>> {
        if (mediaItems.none(TreeItems::isNode)) {
            return Futures.immediateFuture(mediaItems.map { MediaItems.resolve(it, api) })
        }
        return scope.future {
            mediaItems.mapNotNull { item ->
                if (TreeItems.isNode(item)) {
                    tree.queueOf(item.mediaId)?.let { MediaItems.of(it.tracks[it.index]) }
                } else {
                    item
                }
            }.map { MediaItems.resolve(it, api) }
        }
    }

    /** A song picked in the tree brings its whole list; something said aloud, what it finds. */
    override fun onSetMediaItems(
        mediaSession: MediaSession,
        controller: ControllerInfo,
        mediaItems: List<MediaItem>,
        startIndex: Int,
        startPositionMs: Long
    ): ListenableFuture<MediaItemsWithStartPosition> {
        val single = mediaItems.singleOrNull()
        val said = single?.requestMetadata?.searchQuery
        return when {
            single != null && TreeItems.isNode(single) -> play { tree.queueOf(single.mediaId) }

            single != null && single.mediaId.isEmpty() && said != null ->
                play { tree.queueFor(said) }

            else -> super.onSetMediaItems(
                mediaSession,
                controller,
                mediaItems,
                startIndex,
                startPositionMs
            )
        }
    }

    /** "Play" with an empty queue, as a car does when it connects. */
    override fun onPlaybackResumption(
        mediaSession: MediaSession,
        controller: ControllerInfo,
        isForPlayback: Boolean
    ): ListenableFuture<MediaItemsWithStartPosition> = play { tree.lastQueue() }

    private fun play(find: suspend () -> TreeQueue?) = scope.future {
        val queue = if (tree.connected()) find() else null
        // Nothing to play: Media3 leaves the player as it is.
        checkNotNull(queue?.takeIf { it.tracks.isNotEmpty() }) { "Nothing to play" }
        MediaItemsWithStartPosition(
            queue.tracks.map { MediaItems.resolve(MediaItems.of(it), api) },
            queue.index,
            queue.positionMs.takeIf { it > 0 } ?: C.TIME_UNSET
        )
    }

    override fun onGetLibraryRoot(
        session: MediaLibrarySession,
        browser: ControllerInfo,
        params: LibraryParams?
    ): ListenableFuture<LibraryResult<MediaItem>> = Futures.immediateFuture(
        LibraryResult.ofItem(TreeItems.of(MediaNode(MediaTree.ROOT, ""), context), params)
    )

    override fun onGetChildren(
        session: MediaLibrarySession,
        browser: ControllerInfo,
        parentId: String,
        page: Int,
        pageSize: Int,
        params: LibraryParams?
    ): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> = scope.future {
        val nodes = if (tree.connected()) tree.children(parentId) else null
        when {
            nodes != null -> LibraryResult.ofItemList(items(nodes, page, pageSize), params)
            tree.connected() -> LibraryResult.ofError(SessionError.ERROR_BAD_VALUE)
            else -> LibraryResult.ofError(notConnected())
        }
    }

    override fun onGetItem(
        session: MediaLibrarySession,
        browser: ControllerInfo,
        mediaId: String
    ): ListenableFuture<LibraryResult<MediaItem>> = scope.future {
        tree.node(mediaId)?.let { LibraryResult.ofItem(TreeItems.of(it, context), null) }
            ?: LibraryResult.ofError(SessionError.ERROR_BAD_VALUE)
    }

    override fun onSearch(
        session: MediaLibrarySession,
        browser: ControllerInfo,
        query: String,
        params: LibraryParams?
    ): ListenableFuture<LibraryResult<Void>> = scope.future {
        session.notifySearchResultChanged(browser, query, tree.search(query).size, params)
        LibraryResult.ofVoid(params)
    }

    override fun onGetSearchResult(
        session: MediaLibrarySession,
        browser: ControllerInfo,
        query: String,
        page: Int,
        pageSize: Int,
        params: LibraryParams?
    ): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> = scope.future {
        LibraryResult.ofItemList(items(tree.search(query), page, pageSize), params)
    }

    private fun items(nodes: List<MediaNode>, page: Int, pageSize: Int): List<MediaItem> =
        TreeItems.page(nodes, page, pageSize).map { TreeItems.of(it, context) }

    private fun notConnected() = SessionError(
        SessionError.ERROR_SESSION_SETUP_REQUIRED,
        context.getString(R.string.player_car_not_connected)
    )
}

/** Runs [block] as the kind of future Media3 waits for; cancelling it cancels the work. */
internal fun <T> CoroutineScope.future(block: suspend () -> T): ListenableFuture<T> {
    val future = SettableFuture.create<T>()
    val job: Job = launch {
        try {
            future.set(block())
        } catch (
            @Suppress("TooGenericExceptionCaught") failed: Exception
        ) {
            // Handed to Media3, which reports it to the controller (a cancellation included).
            future.setException(failed)
        }
    }
    future.addListener({ if (future.isCancelled) job.cancel() }, Runnable::run)
    return future
}
