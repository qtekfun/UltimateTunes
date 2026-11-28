// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.podcasts

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.qtekfun.ultimatetunes.core.api.PodcastsApi
import com.qtekfun.ultimatetunes.core.api.TunesApi
import com.qtekfun.ultimatetunes.core.api.TunesResult
import com.qtekfun.ultimatetunes.core.api.model.EpisodeId
import com.qtekfun.ultimatetunes.core.api.model.EpisodeProgress
import com.qtekfun.ultimatetunes.core.api.model.EpisodeState
import com.qtekfun.ultimatetunes.core.api.model.PodcastChapter
import com.qtekfun.ultimatetunes.core.api.model.PodcastEpisodeDetail
import com.qtekfun.ultimatetunes.core.api.model.PodcastShowId
import com.qtekfun.ultimatetunes.core.library.PodcastLibrary
import com.qtekfun.ultimatetunes.ui.model.LoadError
import com.qtekfun.ultimatetunes.ui.model.LoadState
import com.qtekfun.ultimatetunes.ui.model.Refresher
import com.qtekfun.ultimatetunes.ui.model.coverUrl
import com.qtekfun.ultimatetunes.ui.model.toLoadError
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class EpisodeContent(
    val row: EpisodeRow,
    val showId: PodcastShowId,
    val showTitle: String,
    val coverUrl: String?,
    val description: String?,
    val chapters: List<PodcastChapter>,
    val onServer: EpisodeState,
    val kept: Boolean
)

data class EpisodeUiState(
    val content: LoadState<EpisodeContent> = LoadState.Loading,
    val busy: Boolean = false,
    val message: LoadError? = null
)

private data class EpisodeAnswer(
    val episode: PodcastEpisodeDetail? = null,
    val error: LoadError? = null,
    /** Made on this screen: shows even for an episode the phone does not keep. */
    val marked: EpisodeProgress? = null
)

private data class Doing(val busy: Boolean = false, val message: LoadError? = null)

/**
 * One episode: its notes and chapters from the server, "played" and "keep" (also with no
 * connection) and asking the server to download it.
 */
@HiltViewModel
class EpisodeViewModel @Inject constructor(
    savedStateHandle: SavedStateHandle,
    private val api: PodcastsApi,
    private val tunes: TunesApi,
    private val podcasts: PodcastLibrary
) : ViewModel() {
    private val id = EpisodeId(checkNotNull(savedStateHandle.get<String>(ARG_ID)))
    private val answer = MutableStateFlow(EpisodeAnswer())
    private val doing = MutableStateFlow(Doing())

    val refresher = Refresher(viewModelScope) { read() }

    val state: StateFlow<EpisodeUiState> = combine(answer, doing) { now, act ->
        EpisodeUiState(content(now), act.busy, act.message)
    }.stateIn(viewModelScope, SharingStarted.Eagerly, EpisodeUiState())

    init {
        refresher.refresh()
    }

    fun setPlayed(played: Boolean) = mark(played = played, keep = null)

    fun setKept(keep: Boolean) = mark(played = null, keep = keep)

    /** Asks the server to download the file. */
    fun request() {
        if (doing.value.busy) return
        doing.value = Doing(busy = true)
        viewModelScope.launch {
            when (val result = api.requestEpisode(id)) {
                is TunesResult.Success -> {
                    answer.update { it.copy(episode = result.value) }
                    doing.value = Doing()
                }

                is TunesResult.Failure -> doing.value = Doing(message = result.toLoadError())
            }
        }
    }

    fun messageShown() {
        doing.update { it.copy(message = null) }
    }

    private fun mark(played: Boolean?, keep: Boolean?) {
        val episode = answer.value.episode ?: return
        val old = answer.value.marked ?: episode.progress
        val wanted = played ?: (old?.played == true)
        // Marking as unplayed starts it over.
        val position = if (played == false) 0 else old?.positionMs ?: 0
        viewModelScope.launch {
            podcasts.saveProgress(episode.id, position, wanted, keep)
            answer.update {
                it.copy(
                    marked = EpisodeProgress(
                        episode.id,
                        position,
                        wanted,
                        keep ?: old?.keep ?: false,
                        episode.addedAt
                    )
                )
            }
            podcasts.send()
        }
    }

    private suspend fun read(): LoadError? = when (val result = api.episode(id)) {
        is TunesResult.Success -> {
            answer.value = EpisodeAnswer(episode = result.value)
            null
        }

        is TunesResult.Failure -> result.toLoadError().also { error ->
            answer.update { it.copy(error = error) }
        }
    }

    private fun content(now: EpisodeAnswer): LoadState<EpisodeContent> {
        val episode = now.episode
            ?: return now.error?.let { LoadState.Failed(it) } ?: LoadState.Loading
        val progress = now.marked ?: episode.progress
        return LoadState.Ready(
            EpisodeContent(
                row = EpisodeRow.of(
                    episode.id,
                    episode.title,
                    episode.publishedAt ?: episode.addedAt,
                    episode.durationMs,
                    progress
                ),
                showId = episode.showId,
                showTitle = episode.showTitle,
                coverUrl = tunes.coverUrl(episode.coverArt),
                description = episode.description,
                chapters = episode.chapters,
                onServer = episode.state,
                kept = progress?.keep == true
            )
        )
    }

    companion object {
        const val ARG_ID = "episodeId"
    }
}
