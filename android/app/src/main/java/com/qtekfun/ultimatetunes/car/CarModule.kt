// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.car

import android.content.Context
import com.qtekfun.ultimatetunes.core.player.session.MediaTree
import com.qtekfun.ultimatetunes.playback.PlaybackStartup
import dagger.Binds
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent

/** The library for a car screen (Android Auto). */
@Module
@InstallIn(SingletonComponent::class)
interface CarModule {
    @Binds
    fun mediaTree(library: CarLibrary): MediaTree

    companion object {
        @Provides
        fun savedServer(startup: PlaybackStartup): SavedServer =
            SavedServer { startup.awaitRestored() }

        @Provides
        fun carTexts(@ApplicationContext context: Context): CarTexts =
            CarTexts { context.getString(it) }
    }
}
