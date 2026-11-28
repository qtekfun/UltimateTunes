// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package com.qtekfun.ultimatetunes.ui.podcasts

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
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
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

const val PODCAST_FOLLOW_TAG = "podcast.follow"
const val PODCAST_AUTO_TAG = "podcast.auto"

/** What the show page can do. */
data class PodcastShowActions(
    val follow: () -> Unit = {},
    val unfollow: () -> Unit = {},
    val setAutoDownload: (Boolean) -> Unit = {},
    val loadMore: () -> Unit = {},
    val refresh: () -> Unit = {},
    val refreshMessageShown: () -> Unit = {},
    val messageShown: () -> Unit = {}
)

@Composable
fun PodcastShowRoute(
    contentPadding: PaddingValues,
    navigator: Navigator,
    viewModel: PodcastShowViewModel = hiltViewModel()
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val refresh by viewModel.refresher.state.collectAsStateWithLifecycle()
    PodcastShowScreen(
        state = state,
        refresh = refresh,
        contentPadding = contentPadding,
        navigator = navigator,
        actions = PodcastShowActions(
            follow = viewModel::follow,
            unfollow = viewModel::unfollow,
            setAutoDownload = viewModel::setAutoDownload,
            loadMore = viewModel::loadMore,
            refresh = viewModel.refresher::refresh,
            refreshMessageShown = viewModel.refresher::messageShown,
            messageShown = viewModel::messageShown
        )
    )
}

@Composable
fun PodcastShowScreen(
    state: PodcastShowUiState,
    refresh: RefreshState,
    contentPadding: PaddingValues,
    navigator: Navigator,
    actions: PodcastShowActions
) {
    val snackbar = rememberScreenSnackbar()
    MessageEffect(state.message, snackbar.state, actions.messageShown)
    val title = (state.content as? LoadState.Ready)?.value?.title
        ?: stringResource(R.string.library_podcasts)
    ScreenScaffold(title = title, onBack = navigator.back, snackbarHost = snackbar.host) { inner ->
        val pull = PageRefresh(refresh, actions.refresh, actions.refreshMessageShown)
        RefreshBox(pull, inner, snackbar) {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(
                    bottom = contentPadding.calculateBottomPadding() + Dimens.SpaceXL
                )
            ) {
                when (val load = state.content) {
                    LoadState.Loading -> item { LoadingState() }

                    is LoadState.Failed -> item { ErrorState(load.error, actions.refresh) }

                    is LoadState.Ready -> {
                        item { Header(load.value, state.busy, actions) }
                        itemsIndexed(load.value.episodes, key = { _, e -> e.id.value }) { i, row ->
                            Episode(
                                row,
                                showDivider = i < load.value.episodes.lastIndex,
                                onClick = { navigator.openEpisode(row.id) }
                            )
                        }
                        if (load.value.hasMore) {
                            item {
                                TextButton(onClick = actions.loadMore, enabled = !state.busy) {
                                    Text(stringResource(R.string.podcast_more))
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun Header(content: PodcastShowContent, busy: Boolean, actions: PodcastShowActions) {
    Column(
        modifier = Modifier.fillMaxWidth().padding(Dimens.ScreenMargin),
        verticalArrangement = Arrangement.spacedBy(Dimens.SpaceM)
    ) {
        Artwork(
            url = content.coverUrl,
            placeholderKey = content.title,
            modifier = Modifier.size(Dimens.ShelfTile).align(Alignment.CenterHorizontally)
        )
        content.author?.let { Text(it, style = MaterialTheme.typography.titleSmall) }
        content.description?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
        if (content.following) {
            OutlinedButton(
                onClick = actions.unfollow,
                enabled = !busy,
                modifier = Modifier.testTag(PODCAST_FOLLOW_TAG)
            ) {
                Text(stringResource(R.string.podcast_unfollow))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(R.string.podcast_auto_download), Modifier.weight(1f))
                Switch(
                    checked = content.autoDownload,
                    onCheckedChange = actions.setAutoDownload,
                    enabled = !busy,
                    modifier = Modifier.testTag(PODCAST_AUTO_TAG)
                )
            }
        } else {
            Button(
                onClick = actions.follow,
                enabled = !busy,
                modifier = Modifier.testTag(PODCAST_FOLLOW_TAG)
            ) {
                Text(stringResource(R.string.podcast_follow))
            }
        }
    }
}

@Composable
private fun Episode(row: EpisodeRow, showDivider: Boolean, onClick: () -> Unit) {
    val details = episodeDetails(row)
    Column(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = Dimens.ScreenMargin)
    ) {
        Text(
            row.title,
            style = MaterialTheme.typography.bodyLarge,
            modifier = Modifier.padding(top = Dimens.SpaceM)
        )
        Text(
            details,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(bottom = Dimens.SpaceS)
        )
        row.heard?.let { heard ->
            LinearProgressIndicator(
                progress = { heard },
                modifier = Modifier.fillMaxWidth().padding(bottom = Dimens.SpaceS)
            )
        }
        if (showDivider) HorizontalDivider()
    }
}

/** Date, length and "Played" of an episode, in one line. */
@Composable
internal fun episodeDetails(row: EpisodeRow): String {
    val date = DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM)
        .format(row.date.atZone(ZoneId.systemDefault()))
    return listOfNotNull(
        date,
        row.minutes?.let { stringResource(R.string.podcast_minutes, it) },
        stringResource(R.string.podcast_played).takeIf { row.played }
    ).joinToString(" · ")
}
