// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.podcasts

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.qtekfun.ultimatetunes.core.api.PodcastsApi
import com.qtekfun.ultimatetunes.core.api.TunesApi
import com.qtekfun.ultimatetunes.core.api.TunesResult
import com.qtekfun.ultimatetunes.core.api.map
import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgress
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisode
import com.qtekfun.ultimatetunes.core.api.model.PodcastShow
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import com.qtekfun.ultimatetunes.core.library.PodcastLibrary
import com.qtekfun.ultimatetunes.ui.model.LoadError
import com.qtekfun.ultimatetunes.ui.model.LoadState
import com.qtekfun.ultimatetunes.ui.model.Refresher
import com.qtekfun.ultimatetunes.ui.model.coverUrl
import com.qtekfun.ultimatetunes.ui.model.toLoadError
import dagger.hilt.android.lifecycle.HiltViewModel
import java.time.Instant
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onStart
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val PAGE = 30
private const val SECONDS_IN_MINUTE = 60
private const val MS_IN_SECOND = 1_000

/** One row of a show's list. */
data class EpisodeRow(
    val id: EpisodeId,
    val title: String,
    val date: Instant,
    val minutes: Long?,
    val played: Boolean,
    /** How much has been heard, 0 to 1; null when not started. */
    val heard: Float?
) {
    companion object {
        fun of(
            id: EpisodeId,
            title: String,
            date: Instant,
            durationMs: Long?,
            at: EpisodeProgress?
        ) = EpisodeRow(
            id = id,
            title = title,
            date = date,
            minutes = durationMs?.let { it / (MS_IN_SECOND * SECONDS_IN_MINUTE) },
            played = at?.played == true,
            heard = at?.takeIf { !it.played && it.positionMs > 0 }?.let { started ->
                durationMs?.let { (started.positionMs.toFloat() / it).coerceIn(0f, 1f) }
            }
        )
    }
}

data class PodcastShowContent(
    val title: String,
    val author: String?,
    val description: String?,
    val coverUrl: String?,
    val following: Boolean,
    val autoDownload: Boolean,
    val episodes: List<EpisodeRow>,
    val hasMore: Boolean
)

data class PodcastShowUiState(
    val content: LoadState<PodcastShowContent> = LoadState.Loading,
    /** A follow or setting under way. */
    val busy: Boolean = false,
    /** A change that failed, shown once. */
    val message: LoadError? = null
)

/** What the server answered about the show. */
private data class Answered(
    val show: PodcastShow? = null,
    val episodes: List<PodcastEpisode> = emptyList(),
    val nextOffset: Int? = null,
    val error: LoadError? = null
)

private data class Change(val busy: Boolean = false, val message: LoadError? = null)

/**
 * A show and its episodes, newest first. The server's answer shows; with no connection, what the
 * catalog keeps of a followed show.
 */
@HiltViewModel
class PodcastShowViewModel @Inject constructor(
    savedStateHandle: SavedStateHandle,
    private val api: PodcastsApi,
    private val tunes: TunesApi,
    private val podcasts: PodcastLibrary
) : ViewModel() {
    private val id = PodcastShowId(checkNotNull(savedStateHandle.get<String>(ARG_ID)))
    private val answered = MutableStateFlow(Answered())
    private val change = MutableStateFlow(Change())

    val refresher = Refresher(viewModelScope) { read() }

    private val stored = combine(
        podcasts.followedShows().map { shows -> shows.firstOrNull { it.id == id } },
        podcasts.episodes(id)
    ) { show, episodes -> show to episodes }

    val state: StateFlow<PodcastShowUiState> =
        combine(answered, stored.onStart { emit(null to emptyList()) }, change) { now, kept, act ->
            PodcastShowUiState(content(now, kept.first, kept.second), act.busy, act.message)
        }.stateIn(viewModelScope, SharingStarted.Eagerly, PodcastShowUiState())

    init {
        refresher.refresh()
    }

    fun follow() = send { api.followShow(id) }

    fun unfollow() = send { api.unfollowShow(id) }

    fun setAutoDownload(on: Boolean) = send { api.followShow(id, autoDownload = on) }

    fun loadMore() {
        val offset = answered.value.nextOffset ?: return
        if (change.value.busy) return
        change.value = Change(busy = true)
        viewModelScope.launch {
            when (val page = api.showEpisodes(id, offset, PAGE)) {
                is TunesResult.Success -> {
                    answered.update {
                        it.copy(
                            episodes = (it.episodes + page.value.episodes).distinctBy { e -> e.id },
                            nextOffset = page.value.nextOffset
                        )
                    }
                    change.value = Change()
                }

                is TunesResult.Failure -> change.value = Change(message = page.toLoadError())
            }
        }
    }

    fun messageShown() {
        change.update { it.copy(message = null) }
    }

    private fun send(call: suspend () -> TunesResult<*>) {
        if (change.value.busy) return
        change.value = Change(busy = true)
        viewModelScope.launch {
            val failed = call() as? TunesResult.Failure
            if (failed == null) {
                podcasts.sync()
                read()
            }
            change.value = Change(message = failed?.toLoadError())
        }
    }

    /** Reads the show and its first page; why it failed, or null. */
    private suspend fun read(): LoadError? {
        val result = when (val show = api.podcastShow(id)) {
            is TunesResult.Success -> api.showEpisodes(id, 0, PAGE).map { page ->
                Answered(show.value, page.episodes, page.nextOffset)
            }

            is TunesResult.Failure -> show
        }
        return when (result) {
            is TunesResult.Success -> {
                answered.value = result.value
                null
            }

            is TunesResult.Failure -> failed(result)
        }
    }

    private fun failed(failure: TunesResult.Failure): LoadError {
        val error = failure.toLoadError()
        answered.update { it.copy(error = error) }
        return error
    }

    private fun content(
        now: Answered,
        kept: PodcastShow?,
        keptEpisodes: List<PodcastEpisode>
    ): LoadState<PodcastShowContent> {
        val show = now.show ?: kept
            ?: return now.error?.let { LoadState.Failed(it) } ?: LoadState.Loading
        val progress = keptEpisodes.associate { it.id to it.progress }
        val episodes = if (now.show != null) now.episodes else keptEpisodes
        return LoadState.Ready(
            PodcastShowContent(
                title = show.title,
                author = show.author,
                description = show.description,
                coverUrl = tunes.coverUrl(show.coverArt),
                following = show.follow != null,
                autoDownload = show.follow?.autoDownload == true,
                // What was heard on this phone may not have reached the server yet.
                episodes = episodes.map { it.copy(progress = progress[it.id] ?: it.progress) }
                    .map { it.toRow() },
                hasMore = now.show != null && now.nextOffset != null
            )
        )
    }

    companion object {
        const val ARG_ID = "showId"
    }
}

internal fun PodcastEpisode.toRow(): EpisodeRow =
    EpisodeRow.of(id, title, publishedAt ?: addedAt, durationMs, progress)
