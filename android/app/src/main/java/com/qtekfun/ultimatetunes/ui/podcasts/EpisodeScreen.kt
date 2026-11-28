// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.podcasts

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.hilt.lifecycle.viewmodel.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.qtekfun.ultimatetunes.R
import com.qtekfun.ultimatetunes.core.api.model.EpisodeState
import com.qtekfun.ultimatetunes.ui.designsystem.Artwork
import com.qtekfun.ultimatetunes.ui.designsystem.ErrorState
import com.qtekfun.ultimatetunes.ui.designsystem.LoadingState
import com.qtekfun.ultimatetunes.ui.designsystem.MessageEffect
import com.qtekfun.ultimatetunes.ui.designsystem.PageRefresh
import com.qtekfun.ultimatetunes.ui.designsystem.RefreshBox
import com.qtekfun.ultimatetunes.ui.designsystem.ScreenScaffold
import com.qtekfun.ultimatetunes.ui.designsystem.rememberScreenSnackbar
import com.qtekfun.ultimatetunes.ui.model.LoadState
import com.qtekfun.ultimatetunes.ui.model.RefreshState
import com.qtekfun.ultimatetunes.ui.navigation.Navigator
import com.qtekfun.ultimatetunes.ui.theme.Dimens

const val EPISODE_PLAYED_TAG = "episode.played"
const val EPISODE_REQUEST_TAG = "episode.request"

private const val SECONDS_IN_MINUTE = 60
private const val SECONDS_IN_HOUR = 3_600
private const val MS_IN_SECOND = 1_000

/** What the episode page can do. */
data class EpisodeActions(
    val setPlayed: (Boolean) -> Unit = {},
    val setKept: (Boolean) -> Unit = {},
    val request: () -> Unit = {},
    val refresh: () -> Unit = {},
    val refreshMessageShown: () -> Unit = {},
    val messageShown: () -> Unit = {}
)

/** `1:02:03`, or `4:30` under an hour. */
internal fun chapterTime(startMs: Long): String {
    val total = startMs / MS_IN_SECOND
    val hours = total / SECONDS_IN_HOUR
    val minutes = total % SECONDS_IN_HOUR / SECONDS_IN_MINUTE
    val seconds = (total % SECONDS_IN_MINUTE).toString().padStart(2, '0')
    return if (hours > 0) {
        "$hours:${minutes.toString().padStart(2, '0')}:$seconds"
    } else {
        "$minutes:$seconds"
    }
}

@Composable
fun EpisodeRoute(
    contentPadding: PaddingValues,
    navigator: Navigator,
    viewModel: EpisodeViewModel = hiltViewModel()
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val refresh by viewModel.refresher.state.collectAsStateWithLifecycle()
    EpisodeScreen(
        state = state,
        refresh = refresh,
        contentPadding = contentPadding,
        navigator = navigator,
        actions = EpisodeActions(
            setPlayed = viewModel::setPlayed,
            setKept = viewModel::setKept,
            request = viewModel::request,
            refresh = viewModel.refresher::refresh,
            refreshMessageShown = viewModel.refresher::messageShown,
            messageShown = viewModel::messageShown
        )
    )
}

@Composable
fun EpisodeScreen(
    state: EpisodeUiState,
    refresh: RefreshState,
    contentPadding: PaddingValues,
    navigator: Navigator,
    actions: EpisodeActions
) {
    val snackbar = rememberScreenSnackbar()
    MessageEffect(state.message, snackbar.state, actions.messageShown)
    ScreenScaffold(
        title = stringResource(R.string.podcast_episode),
        onBack = navigator.back,
        snackbarHost = snackbar.host
    ) { inner ->
        val pull = PageRefresh(refresh, actions.refresh, actions.refreshMessageShown)
        RefreshBox(pull, inner, snackbar) {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(
                    start = Dimens.ScreenMargin,
                    end = Dimens.ScreenMargin,
                    bottom = contentPadding.calculateBottomPadding() + Dimens.SpaceXL
                ),
                verticalArrangement = Arrangement.spacedBy(Dimens.SpaceM)
            ) {
                when (val load = state.content) {
                    LoadState.Loading -> item { LoadingState() }

                    is LoadState.Failed -> item { ErrorState(load.error, actions.refresh) }

                    is LoadState.Ready -> {
                        val episode = load.value
                        item { Heading(episode, navigator) }
                        item { Controls(episode, state.busy, actions) }
                        episode.description?.let { item { Text(it) } }
                        if (episode.chapters.isNotEmpty()) {
                            item {
                                Text(
                                    stringResource(R.string.podcast_chapters),
                                    style = MaterialTheme.typography.titleMedium
                                )
                            }
                            items(episode.chapters, key = { it.startMs }) { chapter ->
                                Text("${chapterTime(chapter.startMs)}  ${chapter.title}")
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun Heading(episode: EpisodeContent, navigator: Navigator) {
    Column(
        modifier = Modifier.fillMaxWidth().padding(top = Dimens.SpaceM),
        verticalArrangement = Arrangement.spacedBy(Dimens.SpaceS)
    ) {
        Artwork(
            url = episode.coverUrl,
            placeholderKey = episode.row.title,
            modifier = Modifier.size(Dimens.ShelfTile).align(Alignment.CenterHorizontally)
        )
        Text(episode.row.title, style = MaterialTheme.typography.titleLarge)
        Text(
            episodeDetails(episode.row),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        TextButton(onClick = { navigator.openShow(episode.showId) }) {
            Text("${stringResource(R.string.podcast_open_show)}: ${episode.showTitle}")
        }
    }
}

@Composable
private fun Controls(episode: EpisodeContent, busy: Boolean, actions: EpisodeActions) {
    Column(verticalArrangement = Arrangement.spacedBy(Dimens.SpaceS)) {
        when (episode.onServer) {
            EpisodeState.READY -> Text(stringResource(R.string.podcast_server_ready))

            EpisodeState.DOWNLOADING -> Text(stringResource(R.string.podcast_server_downloading))

            EpisodeState.REMOTE, EpisodeState.FAILED -> Button(
                onClick = actions.request,
                enabled = !busy,
                modifier = Modifier.testTag(EPISODE_REQUEST_TAG)
            ) {
                Text(stringResource(R.string.podcast_server_download))
            }
        }
        OutlinedButton(
            onClick = { actions.setPlayed(!episode.row.played) },
            modifier = Modifier.testTag(EPISODE_PLAYED_TAG)
        ) {
            val label = if (episode.row.played) {
                R.string.podcast_mark_unplayed
            } else {
                R.string.podcast_mark_played
            }
            Text(stringResource(label))
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.podcast_keep), Modifier.weight(1f))
            Switch(checked = episode.kept, onCheckedChange = actions.setKept)
        }
    }
}
