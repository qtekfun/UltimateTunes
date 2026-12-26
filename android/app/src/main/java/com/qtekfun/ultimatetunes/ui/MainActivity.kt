// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui

import android.app.SearchManager
import android.content.Intent
import android.os.Bundle
import android.provider.MediaStore
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import coil3.ImageLoader
import coil3.compose.setSingletonImageLoaderFactory
import coil3.network.okhttp.OkHttpNetworkFetcherFactory
import coil3.request.crossfade
import com.qtekfun.ultimatetunes.availability.OfflineCoverInterceptor
import com.qtekfun.ultimatetunes.availability.OfflineCovers
import com.qtekfun.ultimatetunes.car.PlayFromSearch
import com.qtekfun.ultimatetunes.core.api.di.TunesHttpClient
import com.qtekfun.ultimatetunes.ui.navigation.AppRoot
import com.qtekfun.ultimatetunes.ui.theme.UltimateTunesTheme
import dagger.hilt.android.AndroidEntryPoint
import javax.inject.Inject
import okhttp3.OkHttpClient

@AndroidEntryPoint
class MainActivity : ComponentActivity() {
    /**
     * The authenticated client: cover URLs carry no key, this client adds it for the configured
     * server only (`TunesApi.coverArtUrl`).
     */
    @Inject
    @TunesHttpClient
    lateinit var httpClient: OkHttpClient

    /** The covers of downloaded songs, shown from the phone. */
    @Inject
    lateinit var offlineCovers: OfflineCovers

    @Inject
    lateinit var playFromSearch: PlayFromSearch

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        playSearched(intent)
    }

    /** "Play …" said to the assistant of the phone. */
    private fun playSearched(intent: Intent) {
        if (intent.action == MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH) {
            playFromSearch.play(intent.getStringExtra(SearchManager.QUERY).orEmpty())
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) playSearched(intent)
        enableEdgeToEdge()
        setContent {
            setSingletonImageLoaderFactory { context ->
                ImageLoader.Builder(context)
                    .components {
                        add(OfflineCoverInterceptor(offlineCovers))
                        add(OkHttpNetworkFetcherFactory(callFactory = { httpClient }))
                    }
                    .crossfade(true)
                    .build()
            }
            UltimateTunesTheme {
                AppRoot()
            }
        }
    }
}
