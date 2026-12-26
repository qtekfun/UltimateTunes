// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import com.qtekfun.ultimatetunes.R
import com.qtekfun.ultimatetunes.availability.Availability
import com.qtekfun.ultimatetunes.core.api.InMemoryServerConfigSource
import com.qtekfun.ultimatetunes.core.api.model.Song
import com.qtekfun.ultimatetunes.core.api.model.SongId
import com.qtekfun.ultimatetunes.core.library.LibraryRepository
import com.qtekfun.ultimatetunes.core.player.session.MediaNode
import com.qtekfun.ultimatetunes.core.player.session.MediaTree
import com.qtekfun.ultimatetunes.core.player.session.PhoneLookup
import com.qtekfun.ultimatetunes.core.player.session.PhonePlayback
import com.qtekfun.ultimatetunes.ui.FakePhoneAvailability
import com.qtekfun.ultimatetunes.ui.FakePlayerController
import com.qtekfun.ultimatetunes.ui.TestCatalog
import com.qtekfun.ultimatetunes.ui.apiWith
import com.qtekfun.ultimatetunes.ui.awaitFirst
import com.qtekfun.ultimatetunes.ui.dropConnection
import com.qtekfun.ultimatetunes.ui.library.OfflineLibrary
import com.qtekfun.ultimatetunes.ui.model.TrackTile
import com.qtekfun.ultimatetunes.ui.tile
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** The car's library over the real local catalog and a fake server. */
class CarLibraryTest {
    private val catalog = TestCatalog().synced()
    private val library = catalog.repository
    private val api = apiWith(catalog.config)
    private val phone = FakePhone()
    private val now = FakePhoneAvailability()
    private val kept = MutableStateFlow<List<TrackTile>>(emptyList())
    private val player = FakePlayerController()
    private val car = car(library)

    private fun car(
        repository: LibraryRepository,
        config: InMemoryServerConfigSource = catalog.config,
        saved: SavedServer = SavedServer { }
    ) = CarLibrary(
        repository,
        api,
        CarAvailability(
            phone,
            now,
            object : OfflineLibrary {
                override val downloads = kept
            }
        ),
        config,
        saved,
        player,
        { "text$it" }
    )

    @AfterEach
    fun close() = catalog.close()

    @Test
    fun `the tree waits for the saved server`() = runBlocking {
        val restored = CompletableDeferred<Unit>()
        val config = InMemoryServerConfigSource()
        val waiting = car(library, config, SavedServer { restored.await() })
        val answer = async(Dispatchers.Unconfined) { waiting.connected() }
        assertFalse(answer.isCompleted)
        restored.complete(Unit)
        assertFalse(answer.await())
        config.set(catalog.config.config.value)
        assertTrue(waiting.connected())
        assertTrue(player.connects > 0)
    }

    @Test
    fun `four tabs at most, all of them folders`() = runBlocking {
        val tabs = checkNotNull(car.children(MediaTree.ROOT))
        assertEquals(car.tabs, tabs.map { it.id })
        assertTrue(tabs.size <= 4)
        assertTrue(tabs.none { it.playable })
        tabs.forEach { assertNotNull(car.children(it.id), it.id) }
        assertNull(car.children("ut:nothing"))
        assertNull(car.children("ut:album:nothing"))
    }

    @Test
    fun `every folder leads to songs`() = runBlocking {
        val seen = mutableListOf<MediaNode>()
        val pending = ArrayDeque(listOf(MediaTree.ROOT))
        while (pending.isNotEmpty()) {
            val inside = checkNotNull(car.children(pending.removeFirst()))
            seen += inside
            pending += inside.filterNot { it.playable }.map { it.id }.filter { it !in DEEP }
            check(seen.size < 5_000)
        }
        val songs = library.songs().first().map { it.id }.toSet()
        val listed = seen.mapNotNull { CarIds.songOf(it.id)?.song }.toSet()
        assertTrue(listed.containsAll(songs))
    }

    @Test
    fun `a song brings the rest of its album`() = runBlocking {
        val album = library.albums().first().map { checkNotNull(library.album(it.id).first()) }
            .maxBy { it.song.size }
        val nodes = checkNotNull(car.children(CarIds.ALBUM + album.id.value))
        val last = nodes.last()
        val queue = checkNotNull(car.queueOf(last.id))
        assertEquals(album.song.map { it.id }, queue.tracks.map { it.id })
        assertEquals(nodes.lastIndex, queue.index)
        assertEquals(last, car.node(last.id))
        // The album changed since: the song asked for is the one that plays.
        val moved = CarIds.song(99, album.song.first().id, CarIds.ALBUM + album.id.value)
        assertEquals(0, car.queueOf(moved)?.index)
        assertNull(car.queueOf(CarIds.song(0, SongId("other"), CarIds.ALBUM + album.id.value)))
        assertNull(car.queueOf(CarIds.ALBUMS))
    }

    @Test
    fun `with no connection only what is on the phone is listed`() = runBlocking {
        val song = library.songs().first().first { it.albumId != null }
        phone.keep(song.id)
        kept.value = listOf(tile(1).copy(id = song.id), tile(2))

        assertEquals(listOf(song.id), songsOf(CarIds.SONGS))
        assertEquals(listOf(song.id), songsOf(CarIds.DOWNLOADS))
        val albums = checkNotNull(car.children(CarIds.ALBUMS)).map { it.id }
        assertEquals(listOf(CarIds.ALBUM + song.albumId?.value), albums)
        assertTrue(checkNotNull(car.children(CarIds.HOME)).none { it.id == CarIds.RADIOS })
        val withIt = library.playlistSongIds().first().filterValues { song.id in it }.keys
        assertEquals(
            withIt.map { CarIds.PLAYLIST + it.value }.toSet(),
            checkNotNull(car.children(CarIds.PLAYLISTS)).map { it.id }.toSet()
        )
        assertEquals(listOf(song.id), car.lastQueue()?.tracks?.map { it.id })
    }

    @Test
    fun `a long list is split by letter`() = runBlocking {
        val many = List(150) { song("s$it", if (it % 2 == 0) "Ábaco $it" else "zorro $it") } +
            song("n", "99 songs")
        val long = car(object : LibraryRepository by library {
            override fun songs() = flowOf(many)
        })
        val letters = checkNotNull(long.children(CarIds.SONGS))
        assertEquals(listOf("#", "A", "Z"), letters.map { it.title })
        val inside = checkNotNull(long.children(letters[1].id))
        assertEquals(75, inside.size)
        val queue = checkNotNull(long.queueOf(inside[3].id))
        assertEquals(75, queue.tracks.size)
        assertEquals(3, queue.index)
        assertEquals("Ábaco 6", queue.tracks[3].title)
    }

    @Test
    fun `a search lists the library first and plays what is picked`() = runBlocking {
        val song = library.songs().first().first()
        val found = car.search(song.title)
        val songs = found.filter { it.playable }
        assertEquals(song.id, CarIds.songOf(songs.first().id)?.song)
        assertTrue(songs.all { it.group == "text${R.string.car_songs}" })
        assertEquals(song.id, car.queueOf(songs.first().id)?.tracks?.first()?.id)
    }

    @Test
    fun `a server that fails is asked again for the same search`() = runBlocking {
        val title = library.songs().first().first().title
        catalog.server.dispatcher.override("ut/v1/search") { dropConnection() }
        val own = car.search(title).count { it.playable }
        assertTrue(own > 0)
        catalog.server.dispatcher.clearOverrides()
        assertTrue(car.search(title).count { it.playable } >= own)
    }

    @Test
    fun `an artist, an album or a playlist said by name plays whole`() = runBlocking {
        val artist = library.artists().first()
            .first { library.artistSongs(it.id).first().isNotEmpty() }
        assertEquals(
            library.artistSongs(artist.id).first().map { it.id },
            car.queueFor(artist.name.uppercase())?.tracks?.map { it.id }
        )
        val playlist = library.playlists().first()
            .first { !library.playlist(it.id).first()?.entry.isNullOrEmpty() }
        assertEquals(
            library.playlist(playlist.id).first()?.entry?.map { it.id },
            car.queueFor(playlist.name)?.tracks?.map { it.id }
        )
    }

    @Test
    fun `what another app asks to play comes from the library alone`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val title = runBlocking { library.songs().first().first().title }
        var asked = 0
        catalog.server.dispatcher.override("ut/v1/search") {
            asked++
            dropConnection()
        }
        PlayFromSearch(car, player, scope).play("nothing is called this")
        assertNull(player.played)
        PlayFromSearch(car, player, scope).play(title)
        runBlocking { player.state.awaitFirst { it.queue.isNotEmpty() } }
        assertEquals(title, player.state.value.current?.title)
        assertEquals(0, asked)
        scope.cancel()
    }

    @Test
    fun `play music goes on with the queue of the server`() = runBlocking {
        val kept = car.queueFor("")
        assertNotNull(kept)
        assertEquals(kept, car.lastQueue())
        // The server does not answer: what was played last, or else any song.
        catalog.server.dispatcher.override("rest/getPlayQueue") { dropConnection() }
        assertTrue(checkNotNull(car.lastQueue()).tracks.isNotEmpty())
    }

    @Test
    fun `the favourite radios play`() = runBlocking {
        val radios = checkNotNull(car.children(CarIds.RADIOS))
        assertTrue(radios.isNotEmpty())
        assertTrue(radios.all { it.playable })
        assertTrue(checkNotNull(car.queueOf(radios.first().id)).tracks.isNotEmpty())
    }

    @Test
    fun `losing the connection is told to the car`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        var told = 0
        scope.launch { car.changes.collect { told++ } }
        assertEquals(0, told)
        now.availability.value = Availability(online = false)
        assertEquals(1, told)
        // More songs on the phone is not a change of the tabs.
        now.availability.value = Availability(online = false, songs = setOf(SongId("a")))
        assertEquals(1, told)
        scope.cancel()
    }

    @Test
    fun `ids from outside are not trusted`() {
        listOf("", "ut:song|", "ut:song|x|a|ut:songs", "ut:song|1|a", "ut:song|1|a|/etc", "a")
            .forEach { assertNull(CarIds.songOf(it), it) }
        assertNull(CarIds.letterOf("ut:letter:A"))
        val query = CarIds.song(2, SongId("a"), CarIds.SEARCH + "a|b:c")
        assertEquals(PickedSong(2, SongId("a"), "ut:search:a|b:c"), CarIds.songOf(query))
        assertEquals("cancion", CarIds.plain(" Canción "))
        assertEquals("#", CarIds.initial(" "))
    }

    private suspend fun songsOf(id: String) =
        checkNotNull(car.children(id)).map { checkNotNull(CarIds.songOf(it.id)).song }

    private fun song(id: String, title: String) = Song(id = SongId(id), title = title)

    private companion object {
        /** Lists of the server, not of the library. */
        val DEEP = setOf(CarIds.RADIOS)
    }
}

/** A phone with a connection until something is kept on it. */
private class FakePhone : PhonePlayback {
    private var songs: Set<SongId>? = null

    fun keep(id: SongId) {
        songs = setOf(id)
    }

    override fun onlyPhone(): Boolean = songs != null

    override suspend fun songs() = PhoneLookup { id -> id.takeIf { it in songs.orEmpty() } }
}
