// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.core.player.session

import android.content.Context
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.text.TextUtils
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.session.LibraryResult
import androidx.media3.session.MediaLibraryService.MediaLibrarySession
import androidx.media3.session.MediaSession.ControllerInfo
import androidx.media3.session.MediaSession.MediaItemsWithStartPosition
import androidx.media3.session.SessionError
import com.qtekfun.ultimatetunes.core.api.TunesApi
import com.qtekfun.ultimatetunes.core.api.model.SongId
import com.qtekfun.ultimatetunes.core.player.PlayableTrack
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkConstructor
import io.mockk.mockkStatic
import io.mockk.unmockkAll
import io.mockk.verify
import java.util.concurrent.ExecutionException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.emptyFlow
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

private const val FOLDER = "ut:albums"
private const val SONG = "ut:song|1|b|ut:albums"

class SessionCallbackTest {
    private val context = mockk<Context> {
        every { packageName } returns "com.example.app"
        every { getString(any()) } returns "Connect first"
    }
    private val api = mockk<TunesApi> {
        every { streamUrl(any()) } answers {
            "https://music.example/rest/stream?id=x".toHttpUrl()
        }
    }
    private val tree = TestTree()
    private val session = mockk<MediaLibrarySession>(relaxed = true)
    private val controller = mockk<ControllerInfo>()
    private val callback =
        SessionCallback(context, mockk(), tree, api, CoroutineScope(Dispatchers.Unconfined))

    @BeforeEach
    fun android() {
        mockkStatic(Uri::class, SystemClock::class, TextUtils::class)
        every { TextUtils.isEmpty(any()) } answers { firstArg<CharSequence?>().isNullOrEmpty() }
        every { Uri.parse(any()) } returns mockk(relaxed = true)
        every { SystemClock.elapsedRealtime() } returns 1
        mockkConstructor(Uri.Builder::class, Bundle::class)
        every { anyConstructed<Uri.Builder>().scheme(any()) } answers { self as Uri.Builder }
        every { anyConstructed<Uri.Builder>().authority(any()) } answers { self as Uri.Builder }
        every { anyConstructed<Uri.Builder>().appendPath(any()) } answers { self as Uri.Builder }
        every { anyConstructed<Uri.Builder>().build() } returns mockk(relaxed = true)
        every { anyConstructed<Bundle>().putInt(any(), any()) } returns Unit
        every { anyConstructed<Bundle>().putString(any(), any()) } returns Unit
    }

    @AfterEach
    fun unmock() = unmockkAll()

    @Test
    fun `a folder is read page by page`() {
        assertEquals(listOf("n0", "n1"), titles(children(FOLDER, page = 0, size = 2)))
        assertEquals(listOf("n2"), titles(children(FOLDER, page = 1, size = 2)))
        assertEquals(emptyList<String>(), titles(children(FOLDER, page = 2, size = 2)))
        assertEquals(3, titles(children(FOLDER, page = 0, size = Int.MAX_VALUE)).size)
        assertEquals(emptyList<String>(), titles(children(FOLDER, page = 1, size = Int.MAX_VALUE)))
    }

    @Test
    fun `folders open and songs play`() {
        val items = checkNotNull(children(FOLDER, 0, 9).value)
        assertTrue(items[0].mediaMetadata.isBrowsable == true)
        assertTrue(items[2].mediaMetadata.isPlayable == true)
    }

    @Test
    fun `an unknown folder and no server are told apart`() {
        assertEquals(SessionError.ERROR_BAD_VALUE, children("ut:nothing", 0, 9).resultCode)
        tree.server = false
        val answer = children(FOLDER, 0, 9)
        assertEquals(SessionError.ERROR_SESSION_SETUP_REQUIRED, answer.resultCode)
        assertEquals("Connect first", answer.sessionError?.message)
    }

    @Test
    fun `the root and single items`() {
        val root = callback.onGetLibraryRoot(session, controller, null).get()
        assertEquals(MediaTree.ROOT, root.value?.mediaId)
        assertEquals("n0", callback.onGetItem(session, controller, "ut:0").get().value?.title())
        assertEquals(
            SessionError.ERROR_BAD_VALUE,
            callback.onGetItem(session, controller, "ut:nothing").get().resultCode
        )
    }

    @Test
    fun `a search says how much it found and then lists it`() {
        callback.onSearch(session, controller, "tide", null).get()
        verify { session.notifySearchResultChanged(controller, "tide", 1, null) }
        val found = callback.onGetSearchResult(session, controller, "tide", 0, 9, null).get()
        assertEquals(listOf("tide"), titles(found))
    }

    @Test
    fun `a song of the tree brings its list and starts there`() {
        val queue = set(item(SONG))
        assertEquals(listOf("a", "b"), queue.mediaItems.map { it.mediaId })
        assertEquals(1, queue.startIndex)
        assertEquals(C.TIME_UNSET, queue.startPositionMs)
        assertTrue(queue.mediaItems.all { it.localConfiguration != null })
    }

    @Test
    fun `something said aloud plays what it finds`() {
        val said = MediaItem.Builder().setRequestMetadata(
            MediaItem.RequestMetadata.Builder().setSearchQuery("tide").build()
        ).build()
        assertEquals(listOf("tide"), set(said).mediaItems.map { it.mediaId })
    }

    @Test
    fun `the app's own queue is left as it is`() {
        val queue = set(item("a"), item("b"), index = 1, position = 5)
        assertEquals(listOf("a", "b"), queue.mediaItems.map { it.mediaId })
        assertEquals(1, queue.startIndex)
        assertEquals(5, queue.startPositionMs)
        assertEquals(listOf("a"), set(item("a")).mediaItems.map { it.mediaId })
    }

    @Test
    fun `a song of the tree can be added to the queue`() {
        val added = callback.onAddMediaItems(
            session,
            controller,
            listOf(item(SONG), item("c"), item("ut:nothing"))
        ).get()
        assertEquals(listOf("b", "c"), added.map { it.mediaId })
    }

    @Test
    fun `playing again goes back to where it was left`() {
        val queue = callback.onPlaybackResumption(session, controller, true).get()
        assertEquals(listOf("last"), queue.mediaItems.map { it.mediaId })
        assertEquals(7_000, queue.startPositionMs)
    }

    @Test
    fun `nothing to play is a failure and not an empty queue`() {
        assertThrows(ExecutionException::class.java) { set(item("ut:nothing")) }
        tree.server = false
        assertThrows(ExecutionException::class.java) { set(item(SONG)) }
    }

    @Test
    fun `an answer nobody waits for is stopped`() {
        val stopped = CompletableDeferred<Unit>()
        val future = CoroutineScope(Dispatchers.Unconfined).future {
            try {
                awaitCancellation()
            } finally {
                stopped.complete(Unit)
            }
        }
        assertFalse(future.isDone)
        future.cancel(false)
        assertTrue(stopped.isCompleted)
    }

    private fun item(id: String) = MediaItem.Builder().setMediaId(id).build()

    private fun MediaItem.title() = mediaMetadata.title?.toString()

    private fun titles(result: LibraryResult<out List<MediaItem>>) =
        checkNotNull(result.value).map { it.title() }

    private fun children(id: String, page: Int, size: Int) =
        callback.onGetChildren(session, controller, id, page, size, null).get()

    private fun set(
        vararg items: MediaItem,
        index: Int = 0,
        position: Long = 0
    ): MediaItemsWithStartPosition =
        callback.onSetMediaItems(session, controller, items.toList(), index, position).get()
}

private class TestTree : MediaTree {
    var server = true
    private val nodes = listOf(
        MediaNode("ut:0", "n0", grid = true),
        MediaNode("ut:1", "n1", coverId = "al-1", group = "G"),
        MediaNode(SONG, "n2", "Artist", playable = true)
    )
    override val tabs = listOf(FOLDER)
    override val changes: Flow<Unit> = emptyFlow()

    override suspend fun connected() = server

    override suspend fun children(parentId: String) = nodes.takeIf { parentId == FOLDER }

    override suspend fun node(id: String) = nodes.firstOrNull { it.id == id }

    override suspend fun search(query: String) = listOf(MediaNode("ut:s", query, playable = true))

    override suspend fun queueOf(id: String) =
        if (id == SONG) TreeQueue(listOf(track("a"), track("b")), 1) else null

    override suspend fun queueFor(query: String) = TreeQueue(listOf(track(query)))

    override suspend fun lastQueue() = TreeQueue(listOf(track("last")), positionMs = 7_000)

    private fun track(id: String) = PlayableTrack(id = SongId(id), title = id, artist = "Artist")
}
