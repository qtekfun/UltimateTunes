// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import com.qtekfun.ultimatetunes.core.api.model.SongId
import com.qtekfun.ultimatetunes.core.player.session.MediaTree
import java.text.Normalizer
import java.util.Locale

/** The ids of what a car browses. They go out to the car and come back: anything may come back. */
internal object CarIds {
    const val HOME = "ut:home"
    const val PLAYLISTS = "ut:playlists"
    const val LIBRARY = "ut:library"
    const val DOWNLOADS = "ut:downloads"

    const val FAVOURITES = "ut:favourites"
    const val RECENT = "ut:recent"
    const val MOST_PLAYED = "ut:most-played"
    const val RADIOS = "ut:radios"
    const val ARTISTS = "ut:artists"
    const val ALBUMS = "ut:albums"
    const val SONGS = "ut:songs"

    /** Followed by an id of the server. */
    const val ALBUM = "ut:album:"
    const val ARTIST = "ut:artist:"
    const val ARTIST_SONGS = "ut:artist-songs:"
    const val PLAYLIST = "ut:playlist:"
    const val RADIO = "ut:radio:"
    const val SEARCH = "ut:search:"

    private const val LETTER = "ut:letter:"
    private const val SONG = "ut:song|"
    private const val SONG_PARTS = 3
    private const val OTHERS = "#"

    /** The part of list [parent] whose names start with [letter]. */
    fun letter(letter: String, parent: String): String = "$LETTER$letter:$parent"

    /** The letter and the list of [id], when it is one of [letter]. */
    fun letterOf(id: String): Pair<String, String>? = id.takeIf { it.startsWith(LETTER) }
        ?.removePrefix(LETTER)
        ?.split(":", limit = 2)
        ?.takeIf { it.size == 2 }
        ?.let { (letter, parent) -> letter to parent }

    /** The song at [index] of list [parent]. */
    fun song(index: Int, song: SongId, parent: String): String = "$SONG$index|${song.value}|$parent"

    fun songOf(id: String): PickedSong? {
        val parts = id.takeIf { it.startsWith(SONG) }
            ?.removePrefix(SONG)
            ?.split("|", limit = SONG_PARTS)
            ?.takeIf { it.size == SONG_PARTS && it.last().startsWith(MediaTree.PREFIX) }
        val index = parts?.first()?.toIntOrNull()
        return if (index == null) null else PickedSong(index, SongId(parts[1]), parts.last())
    }

    /** The letter [name] is filed under, without accents; [OTHERS] for digits and signs. */
    fun initial(name: String): String = Normalizer.normalize(name.trim(), Normalizer.Form.NFD)
        .firstOrNull()
        ?.takeIf(Char::isLetter)
        ?.toString()
        ?.uppercase(Locale.ROOT)
        ?: OTHERS

    /** [text] to compare names: no accents, no capitals. */
    fun plain(text: String): String = Normalizer.normalize(text.trim(), Normalizer.Form.NFD)
        .filterNot { Character.getType(it) == Character.NON_SPACING_MARK.toInt() }
        .lowercase(Locale.ROOT)
}

/** A song a car asked for: which one, of which list. */
internal data class PickedSong(val index: Int, val song: SongId, val parent: String)
