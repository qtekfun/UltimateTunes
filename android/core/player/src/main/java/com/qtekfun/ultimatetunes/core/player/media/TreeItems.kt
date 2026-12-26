// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

@file:OptIn(UnstableApi::class)

package com.qtekfun.ultimatetunes.core.player.media

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import android.os.Bundle
import androidx.annotation.OptIn
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaConstants
import com.qtekfun.ultimatetunes.core.player.session.MediaNode
import com.qtekfun.ultimatetunes.core.player.session.MediaTree

/** [MediaNode] as the Media3 item a car screen lists. */
object TreeItems {
    /** Authority of the covers a car reads (Android Auto accepts only local addresses). */
    private const val COVERS = ".covers"

    fun isNode(item: MediaItem): Boolean = item.mediaId.startsWith(MediaTree.PREFIX)

    /** Page [page] of [size] of [nodes]. */
    fun page(nodes: List<MediaNode>, page: Int, size: Int): List<MediaNode> {
        val from = page.toLong() * size
        return if (from >= nodes.size) emptyList() else nodes.drop(from.toInt()).take(size)
    }

    fun of(node: MediaNode, context: Context): MediaItem = MediaItem.Builder()
        .setMediaId(node.id)
        .setMediaMetadata(
            MediaMetadata.Builder()
                .setTitle(node.title)
                .setSubtitle(node.subtitle)
                .setArtist(node.subtitle)
                .setIsPlayable(node.playable)
                .setIsBrowsable(!node.playable)
                .setArtworkUri(node.coverId?.let { coverUri(it, context) })
                .setExtras(styleOf(node))
                .build()
        )
        .build()

    /** The address of cover [id] on this phone. */
    fun coverUri(id: String, context: Context): Uri = Uri.Builder()
        .scheme(ContentResolver.SCHEME_CONTENT)
        .authority(context.packageName + COVERS)
        .appendPath(id)
        .build()

    private fun styleOf(node: MediaNode): Bundle = Bundle().apply {
        val style = if (node.grid) {
            MediaConstants.EXTRAS_VALUE_CONTENT_STYLE_GRID_ITEM
        } else {
            MediaConstants.EXTRAS_VALUE_CONTENT_STYLE_LIST_ITEM
        }
        putInt(MediaConstants.EXTRAS_KEY_CONTENT_STYLE_BROWSABLE, style)
        putInt(
            MediaConstants.EXTRAS_KEY_CONTENT_STYLE_PLAYABLE,
            MediaConstants.EXTRAS_VALUE_CONTENT_STYLE_LIST_ITEM
        )
        node.group?.let { putString(MediaConstants.EXTRAS_KEY_CONTENT_STYLE_GROUP_TITLE, it) }
    }
}
