// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import com.qtekfun.ultimatetunes.availability.OfflineCovers
import java.io.File
import java.io.IOException

/**
 * The covers a car shows: those kept with the downloads, else a small cache of its own, filled
 * from the server with [fetch]. Called from several threads at once.
 */
class CarCovers(
    private val kept: OfflineCovers,
    private val folder: File,
    private val fetch: (String) -> ByteArray?
) {
    /** The cover [id] as a file, or null when it cannot be had. Blocks. */
    fun file(id: String): File? {
        if (id.isEmpty() || id.length > MAX_ID) return null
        val cached = File(folder, OfflineCovers.nameOf(id))
        return kept.fileOf(id) ?: cached.takeIf { it.isFile } ?: fetch(id)?.let { save(it, cached) }
    }

    /** Whole or not at all: another thread may be reading or writing the same cover. */
    private fun save(bytes: ByteArray, to: File): File? = try {
        folder.mkdirs()
        val part = File.createTempFile("cover", PART, folder)
        part.writeBytes(bytes)
        part.renameTo(to)
        trim()
        to.takeIf { it.isFile }
    } catch (ignored: IOException) {
        null
    }

    private fun trim() {
        val files = folder.listFiles { file -> !file.name.endsWith(PART) }.orEmpty()
        if (files.size > MAX_FILES) {
            files.sortedBy {
                it.lastModified()
            }.take(files.size - MAX_FILES).forEach { it.delete() }
        }
    }

    companion object {
        /** Covers kept, each a few tens of kilobytes. */
        const val MAX_FILES = 400
        private const val MAX_ID = 256
        private const val PART = ".part"
    }
}
