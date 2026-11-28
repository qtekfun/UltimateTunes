// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.library

import com.qtekfun.ultimatetunes.core.api.PodcastsApi
import com.qtekfun.ultimatetunes.core.library.LocalCatalog
import com.qtekfun.ultimatetunes.core.library.PodcastLibrary
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.components.SingletonComponent
import javax.inject.Singleton

/** The podcast part of whatever catalog is bound (tests bind their own). */
@Module
@InstallIn(SingletonComponent::class)
object PodcastModule {
    @Provides
    @Singleton
    fun podcastLibrary(catalog: LocalCatalog, api: PodcastsApi): PodcastLibrary =
        catalog.podcasts(api)
}
