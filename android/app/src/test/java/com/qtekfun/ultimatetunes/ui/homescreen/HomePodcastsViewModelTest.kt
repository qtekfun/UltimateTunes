// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.homescreen

import com.qtekfun.ultimatetunes.core.api.fake.FakeTunesServer
import com.qtekfun.ultimatetunes.ui.MainDispatcherExtension
import com.qtekfun.ultimatetunes.ui.TestCatalog
import com.qtekfun.ultimatetunes.ui.closeForTest
import com.qtekfun.ultimatetunes.ui.connectedApi
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.extension.ExtendWith

@ExtendWith(MainDispatcherExtension::class)
class HomePodcastsViewModelTest {
    private lateinit var server: FakeTunesServer
    private val catalog = TestCatalog()
    private var model: HomePodcastsViewModel? = null

    @BeforeEach
    fun setUp() {
        server = FakeTunesServer().start()
    }

    @AfterEach
    fun tearDown() {
        model?.closeForTest()
        server.close()
        catalog.close()
    }

    @Test
    fun `shows what is being heard and what is new, each once`() = runBlocking {
        val created = HomePodcastsViewModel(connectedApi(server), catalog.podcasts)
        model = created

        // The two lists come from two flows: wait for both.
        val shelves = created.state.first { it.inProgress.isNotEmpty() && it.new.isNotEmpty() }

        assertEquals("Slack water", shelves.inProgress.single().title)
        assertTrue(shelves.new.none { it.id == shelves.inProgress.single().id })
    }
}
