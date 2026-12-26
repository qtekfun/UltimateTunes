// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import com.qtekfun.ultimatetunes.R
import com.qtekfun.ultimatetunes.availability.OfflineCovers
import com.qtekfun.ultimatetunes.availability.PhoneAvailability
import com.qtekfun.ultimatetunes.core.api.ServerConfigSource
import com.qtekfun.ultimatetunes.core.api.TunesApi
import com.qtekfun.ultimatetunes.core.api.TunesResult
import com.qtekfun.ultimatetunes.core.api.model.Album
import com.qtekfun.ultimatetunes.core.api.model.AlbumId
import com.qtekfun.ultimatetunes.core.api.model.Artist
import com.qtekfun.ultimatetunes.core.api.model.ArtistId
import com.qtekfun.ultimatetunes.core.api.model.Playlist
import com.qtekfun.ultimatetunes.core.api.model.PlaylistId
import com.qtekfun.ultimatetunes.core.api.model.RadioStation
import com.qtekfun.ultimatetunes.core.api.model.Song
import com.qtekfun.ultimatetunes.core.api.model.SongId
import com.qtekfun.ultimatetunes.core.library.CatalogMatches
import com.qtekfun.ultimatetunes.core.library.LibraryRepository
import com.qtekfun.ultimatetunes.core.library.SongRef
import com.qtekfun.ultimatetunes.core.player.session.MediaNode
import com.qtekfun.ultimatetunes.core.player.session.MediaTree
import com.qtekfun.ultimatetunes.core.player.session.PhoneLookup
import com.qtekfun.ultimatetunes.core.player.session.PhonePlayback
import com.qtekfun.ultimatetunes.core.player.session.TreeQueue
import com.qtekfun.ultimatetunes.playback.PlayerController
import com.qtekfun.ultimatetunes.playback.toPlayable
import com.qtekfun.ultimatetunes.ui.library.OfflineLibrary
import com.qtekfun.ultimatetunes.ui.model.TrackTile
import com.qtekfun.ultimatetunes.ui.model.toTile
import javax.inject.Inject
import javax.inject.Singleton
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

/** Waits for the saved server at start (`PlaybackStartup`). */
fun interface SavedServer {
    suspend fun awaitRestored()
}

/** Texts of the car screen by resource. */
fun interface CarTexts {
    operator fun get(text: Int): String
}

/** What plays from the phone, and when only that can. */
class CarAvailability @Inject constructor(
    val phone: PhonePlayback,
    val availability: PhoneAvailability,
    val offline: OfflineLibrary
)

/**
 * The library on the phone as a car browses it: Home, Playlists, Library and Downloads. With no
 * connection it lists only what can play. Long lists are split by letter, which is easier to use
 * while driving than a long scroll.
 */
@Suppress("TooManyFunctions", "LongParameterList") // One function per list of the car screen.
@Singleton
class CarLibrary @Inject constructor(
    private val library: LibraryRepository,
    private val api: TunesApi,
    private val here: CarAvailability,
    private val server: ServerConfigSource,
    private val saved: SavedServer,
    private val player: PlayerController,
    private val texts: CarTexts
) : MediaTree {
    /** The last search and its songs: a car asks for the results page by page, then for a song. */
    @Volatile
    private var lastSearch: Triple<String, Boolean, Found>? = null

    override val tabs = listOf(CarIds.HOME, CarIds.PLAYLISTS, CarIds.LIBRARY, CarIds.DOWNLOADS)

    override val changes: Flow<Unit> = combine(
        server.config.map { it?.baseUrl },
        here.availability.availability.map { it.onlyPhone }.distinctUntilChanged(),
        ::Pair
    ).distinctUntilChanged().drop(1).map { }

    override suspend fun connected(): Boolean {
        saved.awaitRestored()
        // The history and the queue of other devices follow the player (ListeningSync), which
        // only the screens connect to otherwise.
        player.connect()
        return server.config.value != null
    }

    override suspend fun children(parentId: String): List<MediaNode>? {
        val visible = visible()
        val letter = CarIds.letterOf(parentId)
        // The songs of a letter are a list of their own, to play only those (songs()).
        if (letter != null && letter.second != CarIds.SONGS) {
            return whole(letter.second, visible)
                ?.filter { CarIds.initial(it.title) == letter.first }
        }
        return when (parentId) {
            MediaTree.ROOT -> tabs.map(::folder)
            CarIds.HOME -> home(visible)
            CarIds.LIBRARY -> listOf(CarIds.ARTISTS, CarIds.ALBUMS, CarIds.SONGS).map(::folder)
            CarIds.RADIOS -> radios().map(::nodeOf)
            else -> whole(parentId, visible)?.let { byLetter(it, parentId) }
        }
    }

    override suspend fun node(id: String): MediaNode? {
        val picked = CarIds.songOf(id)
        return if (picked == null) {
            FOLDERS[id]?.let { folder(id) }
        } else {
            songs(picked.parent, visible())?.getOrNull(picked.index)
                ?.let { nodeOf(it, picked.index, picked.parent) }
        }
    }

    private suspend fun home(visible: Visible): List<MediaNode> {
        val radios = if (visible.onlyPhone) emptyList() else listOf(folder(CarIds.RADIOS))
        val folders = listOf(CarIds.RECENT, CarIds.FAVOURITES, CarIds.MOST_PLAYED).map(::folder)
        val played = library.recentlyPlayedAlbums(SHELF).first().filter(visible::shows)
        val added = library.recentlyAddedAlbums(SHELF).first().filter(visible::shows)
        return folders + radios +
            played.map { nodeOf(it).copy(group = texts[R.string.car_recently_played]) } +
            added.map { nodeOf(it).copy(group = texts[R.string.car_recently_added]) }
    }

    /** Everything in list [id], not split; null when there is no such list. */
    private suspend fun whole(id: String, visible: Visible): List<MediaNode>? = when {
        id == CarIds.PLAYLISTS -> library.playlists().first().filter(visible::shows).map(::nodeOf)
        id == CarIds.ARTISTS -> library.artists().first().filter(visible::shows).map(::nodeOf)
        id == CarIds.ALBUMS -> library.albums().first().filter(visible::shows).map(::nodeOf)
        id.startsWith(CarIds.ARTIST) -> artist(ArtistId(id.removePrefix(CarIds.ARTIST)), visible)
        else -> songs(id, visible)?.mapIndexed { index, song -> nodeOf(song, index, id) }
    }

    private suspend fun artist(id: ArtistId, visible: Visible): List<MediaNode>? =
        library.artist(id).first()?.let { artist ->
            val all = MediaNode(
                CarIds.ARTIST_SONGS + id.value,
                texts[R.string.car_all_songs],
                coverId = artist.coverArt?.value
            )
            listOf(all) + artist.album.filter(visible::shows).map(::nodeOf)
        }

    /** The songs of list [id] that can play now; null when it is not a list of songs. */
    private suspend fun songs(id: String, visible: Visible): List<TrackTile>? {
        val letter = CarIds.letterOf(id)
        if (letter != null) {
            return songs(letter.second, visible)
                ?.filter { CarIds.initial(it.title) == letter.first }
        }
        val songs = when (id) {
            CarIds.SONGS -> library.songs().first().tiles()
            CarIds.FAVOURITES -> library.favouriteSongs().first().tiles()
            CarIds.RECENT -> library.recentlyPlayedSongs(MANY).first().tiles()
            CarIds.MOST_PLAYED -> library.mostPlayedSongs(MANY).first().tiles()
            CarIds.DOWNLOADS -> here.offline.downloads.first()
            else -> songsInside(id)
        }
        return songs?.let(visible::playable)
    }

    private suspend fun songsInside(id: String): List<TrackTile>? = when {
        id.startsWith(CarIds.ALBUM) ->
            library.album(AlbumId(id.removePrefix(CarIds.ALBUM))).first()?.song?.tiles()

        id.startsWith(CarIds.PLAYLIST) ->
            library.playlist(PlaylistId(id.removePrefix(CarIds.PLAYLIST))).first()?.entry?.tiles()

        id.startsWith(CarIds.ARTIST_SONGS) ->
            library.artistSongs(ArtistId(id.removePrefix(CarIds.ARTIST_SONGS))).first().tiles()

        id.startsWith(CarIds.SEARCH) -> find(id.removePrefix(CarIds.SEARCH)).songs

        else -> null
    }

    private fun byLetter(nodes: List<MediaNode>, parent: String): List<MediaNode> =
        if (nodes.size <= LONG || parent !in SPLIT) {
            nodes
        } else {
            nodes.groupBy { CarIds.initial(it.title) }.toSortedMap().map { (letter, inside) ->
                MediaNode(
                    CarIds.letter(letter, parent),
                    letter,
                    grid = inside.first().id.startsWith(CarIds.ALBUM)
                )
            }
        }

    override suspend fun search(query: String): List<MediaNode> {
        val found = find(query)
        val parent = CarIds.SEARCH + query
        return found.library.artists.take(SHELF).map { it.grouped(R.string.car_artists) } +
            found.library.albums.take(SHELF).map {
                nodeOf(it).copy(group = texts[R.string.car_albums])
            } +
            found.songs.mapIndexed { index, song ->
                nodeOf(song, index, parent).copy(group = texts[R.string.car_songs])
            }
    }

    private fun Artist.grouped(text: Int) = nodeOf(this).copy(group = texts[text])

    /** The library first; the rest of the music only when the server can be asked. */
    private suspend fun find(query: String): Found {
        val visible = visible()
        lastSearch?.takeIf { it.first == query && it.second == visible.onlyPhone }
            ?.let { return it.third }
        val matches = library.search(query)
        val own = visible.playable(matches.songs.tiles())
        val answer = if (visible.onlyPhone || query.isBlank()) null else api.search(query, MANY)
        val others = (answer as? TunesResult.Success)?.value?.tracks.orEmpty()
            .map { it.toTile(api) }
        val library = matches.copy(
            artists = matches.artists.filter(visible::shows),
            albums = matches.albums.filter(visible::shows)
        )
        val found = Found(library, (own + others).distinctBy { it.id })
        // A server that did not answer is asked again next time.
        if (answer == null || answer is TunesResult.Success) {
            lastSearch = Triple(query, visible.onlyPhone, found)
        }
        return found
    }

    override suspend fun queueOf(id: String): TreeQueue? {
        val picked = CarIds.songOf(id)
        return when {
            picked != null -> queueOf(picked)
            id.startsWith(CarIds.RADIO) -> radio(SongId(id.removePrefix(CarIds.RADIO)))
            else -> null
        }
    }

    private suspend fun queueOf(picked: PickedSong): TreeQueue? {
        val songs = songs(picked.parent, visible()).orEmpty()
        // The list may have changed since the car read it: the song counts, not its place.
        val index = picked.index.takeIf { songs.getOrNull(it)?.id == picked.song }
            ?: songs.indexOfFirst { it.id == picked.song }
        return if (index < 0) null else queue(songs, index)
    }

    override suspend fun queueFor(query: String): TreeQueue? =
        if (query.isBlank()) lastQueue() else queueFor(query, find(query))

    /** As [queueFor], with the library alone: nothing the server would have to download. */
    suspend fun ownQueueFor(query: String): TreeQueue? = if (query.isBlank()) {
        lastQueue()
    } else {
        val matches = library.search(query)
        queueFor(query, Found(matches, visible().playable(matches.songs.tiles())))
    }

    private suspend fun queueFor(query: String, found: Found): TreeQueue? {
        val wanted = CarIds.plain(query)
        val visible = visible()
        val artist = found.library.artists.firstOrNull { CarIds.plain(it.name) == wanted }
        val album = found.library.albums.firstOrNull { CarIds.plain(it.name) == wanted }
        val playlist = library.playlists().first().firstOrNull { CarIds.plain(it.name) == wanted }
        val list = when {
            artist != null -> CarIds.ARTIST_SONGS + artist.id.value
            playlist != null -> CarIds.PLAYLIST + playlist.id.value
            album != null -> CarIds.ALBUM + album.id.value
            else -> null
        }
        return queue(list?.let { songs(it, visible) }?.ifEmpty { null } ?: found.songs)
    }

    /** The queue kept on the server, else what was played last, else what is on the phone. */
    override suspend fun lastQueue(): TreeQueue? {
        val visible = visible()
        val kept = if (visible.onlyPhone) {
            null
        } else {
            (api.playQueue() as? TunesResult.Success)?.value
        }
        val songs = kept?.entry.orEmpty().tiles()
        return if (kept != null && songs.isNotEmpty()) {
            val index = songs.indexOfFirst { it.id == kept.current }
            queue(songs, index.coerceAtLeast(0))
                ?.copy(positionMs = kept.position?.takeIf { index >= 0 } ?: 0)
        } else {
            listOf(CarIds.RECENT, CarIds.DOWNLOADS, CarIds.SONGS)
                .firstNotNullOfOrNull { songs(it, visible)?.ifEmpty { null } }
                ?.let { queue(it) }
        }
    }

    private suspend fun radio(seed: SongId): TreeQueue? =
        (api.radio(seed) as? TunesResult.Success)?.value
            ?.let { radio -> queue(radio.items.map { it.toTile(api) }) }

    private suspend fun radios(): List<RadioStation> =
        (api.listenNow() as? TunesResult.Success)?.value?.favouriteRadios.orEmpty()

    private fun queue(songs: List<TrackTile>, index: Int = 0): TreeQueue? =
        songs.takeIf { it.isNotEmpty() }?.let { TreeQueue(it.map(TrackTile::toPlayable), index) }

    private fun List<Song>.tiles(): List<TrackTile> = map { it.toTile(api) }

    private suspend fun visible(): Visible = if (here.phone.onlyPhone()) {
        Visible(here.phone.songs(), library.songRefs().first(), library.playlistSongIds().first())
    } else {
        Visible(null)
    }

    private fun folder(id: String) = MediaNode(
        id,
        FOLDERS[id]?.let { texts[it] }.orEmpty(),
        grid = id == CarIds.ALBUMS || id == CarIds.HOME
    )

    private fun nodeOf(album: Album) = MediaNode(
        CarIds.ALBUM + album.id.value,
        album.name,
        album.displayArtist ?: album.artist,
        album.coverArt?.value
    )

    private fun nodeOf(artist: Artist) = MediaNode(
        CarIds.ARTIST + artist.id.value,
        artist.name,
        coverId = artist.coverArt?.value,
        grid = true
    )

    private fun nodeOf(playlist: Playlist) = MediaNode(
        CarIds.PLAYLIST + playlist.id.value,
        playlist.name,
        coverId = playlist.coverArt?.value
    )

    private fun nodeOf(radio: RadioStation) = MediaNode(
        CarIds.RADIO + radio.seedId.value,
        radio.title,
        radio.subtitle,
        radio.coverArt.value,
        playable = true
    )

    private fun nodeOf(song: TrackTile, index: Int, parent: String) = MediaNode(
        CarIds.song(index, song.id, parent),
        song.title,
        song.artist,
        song.coverUrl?.let(OfflineCovers::coverIdOf),
        playable = true
    )

    private data class Found(val library: CatalogMatches, val songs: List<TrackTile>)

    private companion object {
        /** Albums of each shelf of Home. */
        const val SHELF = 12

        /** Songs of a list that has no end of its own. */
        const val MANY = 50

        /** From this many on, a list is split by letter. */
        const val LONG = 100

        val SPLIT = setOf(CarIds.ARTISTS, CarIds.ALBUMS, CarIds.SONGS)

        val FOLDERS = mapOf(
            CarIds.HOME to R.string.car_home,
            CarIds.PLAYLISTS to R.string.car_playlists,
            CarIds.LIBRARY to R.string.car_library,
            CarIds.DOWNLOADS to R.string.car_downloads,
            CarIds.FAVOURITES to R.string.car_favourites,
            CarIds.RECENT to R.string.car_recent_songs,
            CarIds.MOST_PLAYED to R.string.car_most_played,
            CarIds.RADIOS to R.string.car_radios,
            CarIds.ARTISTS to R.string.car_artists,
            CarIds.ALBUMS to R.string.car_albums,
            CarIds.SONGS to R.string.car_songs
        )
    }
}

/** What can be listed now; [lookup] is null when everything can. */
private class Visible(
    private val lookup: PhoneLookup?,
    refs: List<SongRef> = emptyList(),
    private val entries: Map<PlaylistId, List<SongId>> = emptyMap()
) {
    val onlyPhone: Boolean get() = lookup != null

    private val here = refs.filter { lookup?.phoneId(it.id) != null }
    private val albums = here.mapNotNullTo(HashSet()) { it.albumId }
    private val artists = here.flatMapTo(HashSet()) { listOfNotNull(it.artistId, it.albumArtistId) }

    fun shows(album: Album): Boolean = lookup == null || album.id in albums

    fun shows(artist: Artist): Boolean = lookup == null || artist.id in artists

    fun shows(playlist: Playlist): Boolean = lookup == null ||
        entries[playlist.id].orEmpty().any { lookup.phoneId(it) != null }

    /** The songs of [tracks] that can play, under the id they play under. */
    fun playable(tracks: List<TrackTile>): List<TrackTile> = if (lookup == null) {
        tracks
    } else {
        tracks.mapNotNull { track ->
            lookup.phoneId(track.id)?.let { id ->
                if (id == track.id) track else track.copy(id = id, isExternal = false)
            }
        }
    }
}
