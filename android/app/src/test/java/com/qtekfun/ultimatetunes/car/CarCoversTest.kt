// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import com.qtekfun.ultimatetunes.availability.OfflineCovers
import java.io.File
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class CarCoversTest {
    @TempDir
    lateinit var folder: File

    private val fetched = mutableListOf<String>()
    private val kept by lazy { OfflineCovers(File(folder, "kept")) }
    private val cache by lazy { File(folder, "car") }
    private val covers by lazy {
        CarCovers(kept, cache) { id ->
            fetched += id
            if (id == "gone") null else id.encodeToByteArray()
        }
    }

    @Test
    fun `the cover of a download is not asked for`() = runBlocking {
        kept.keep(setOf("al-1")) { byteArrayOf(7) }
        assertArrayEquals(byteArrayOf(7), covers.file("al-1")?.readBytes())
        assertEquals(emptyList<String>(), fetched)
    }

    @Test
    fun `another is asked for once`() {
        repeat(2) { assertEquals("al-2", covers.file("al-2")?.readText()) }
        assertEquals(listOf("al-2"), fetched)
    }

    @Test
    fun `none when the server has none`() {
        assertNull(covers.file("gone"))
        assertNull(covers.file(""))
        assertNull(covers.file("x".repeat(300)))
        assertEquals(listOf("gone"), fetched)
    }

    @Test
    fun `an id cannot leave the folder`() {
        assertEquals(cache, covers.file("../../secret")?.parentFile)
    }

    @Test
    fun `the oldest go when there are too many`() {
        cache.mkdirs()
        repeat(CarCovers.MAX_FILES) { File(cache, "old$it").setOld(it) }
        assertTrue(checkNotNull(covers.file("new")).isFile)
        assertEquals(CarCovers.MAX_FILES, cache.list()?.size)
        assertTrue(!File(cache, "old0").exists())
    }

    private fun File.setOld(n: Int) {
        writeText("x")
        setLastModified(1_000_000L + n * 1_000L)
    }
}
